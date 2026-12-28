//! The Chief: which model leads a chat, and what the chat is told about its agents.
//!
//! A Chief on Codex leads the chat itself. The chat runs the Chief's model, and the other Codex
//! roles are its own subagents. With a Chief on another tool the chat passes the user's messages
//! on with `orchestra chief` and shows the answers.

use super::orchestra_panel_sets::{read_effective_roles, resolve_orchestra_home};
use super::*;
use std::collections::HashMap;
use std::io::Write;
use std::path::{Path, PathBuf};
use std::sync::atomic::{AtomicBool, Ordering};

/// How a Chief works. The Antigravity hook reads the same file.
const RULES: &str = include_str!("orchestra_chief_rules.md");
/// How a Chief uses the roles that listen and watch. It is told only when one of them has a model.
const MEDIA_RULES: &str = include_str!("orchestra_media_rules.md");
const REPLACED: &str =
    "Bu sohbetteki önceki Orchestra talimatlarının yerine artık şunlar geçerli.\n";
const PAUSED: &str = "Orchestra duraklatıldı: kullanıcı /model ile tek bir model seçti.";
const CLOSED: &str = "Orchestra kapatıldı: kayıtlı rol ataması kalmadı.";
const CANCELLED: &str = "Bu sohbetteki önceki Orchestra rol atamaları artık geçerli değil. İşi \
    Chief'e, başka bir sağlayıcıya veya başka bir modele devretme; seçili modelle yap. Alt ajan \
    gerekirse o da seçili modeli kullansın.";
/// Newer models run commands in a script. It returns to the model every 30 seconds unless it says
/// otherwise, and each time costs a model call. A message from the user ends the wait early.
const WAIT: &str = "İş dakikalar sürebilir. Komut bitene kadar tek çağrıda bekle: session_id \
    döndükçe boş write_stdin'i (yield_time_ms 300000) yinele. exec betiğinde bu döngüyü betiğin \
    içine yaz ve ilk satıra // @exec: {\"yield_time_ms\": 3600000} koy.";
/// PowerShell before version 7.3 loses a `"` inside a message.
const QUOTE: &str = if cfg!(windows) {
    " ve \" yerine ”"
} else {
    ""
};
const LOW_QUOTA: &str = "Codex'in 5 saatlik kotası azaldı. Bir iş hem codex hem antigravity \
    rolüne uyuyorsa antigravity rolünü seç.";

/// What is known about a chat.
#[derive(Default)]
struct Chat {
    /// The Chief whose model the chat runs.
    chief: Option<Assignment>,
    /// What the chat ran before that. None if it was started with the Chief's model.
    own: Option<ModelChoice>,
    /// What the chat was told last, and the position in the chat at that time.
    told: Option<(String, Position)>,
    knows_low_quota: bool,
}

type ModelChoice = (String, Option<ReasoningEffortConfig>);

/// The newest turn, and whether there are turns at all. Codex forgets the first one when a chat
/// is opened again.
type Position = (Option<String>, bool);

/// Kept outside `ChatWidget` because Codex builds a new widget whenever the user switches chats.
static CHATS: LazyLock<Mutex<HashMap<ThreadId, Chat>>> = LazyLock::new(Mutex::default);

/// Has the user saved roles since Codex was started?
static SAVED: AtomicBool = AtomicBool::new(false);

fn with_chat<T>(id: ThreadId, change: impl FnOnce(&mut Chat) -> T) -> Option<T> {
    CHATS
        .lock()
        .ok()
        .map(|mut chats| change(chats.entry(id).or_default()))
}

/// Is one of these options among the words that started Codex? Words after `--` are a prompt.
pub(crate) fn started_with(args: impl Iterator<Item = String>, options: &[&str]) -> bool {
    args.take_while(|arg| arg != "--")
        .any(|arg| options.iter().any(|option| arg.starts_with(option)))
}

/// A model that the user has chosen while starting Codex leads the chats until roles are saved.
/// The models of the roles do not exist at another provider, so there it always leads.
fn launched_with_a_model(config: &Config) -> bool {
    let chosen = |key, options: &[&str]| {
        crate::app_server_session::launch_value(&config.config_layer_stack, key).is_some()
            || started_with(std::env::args(), options)
    };
    chosen("model_provider", &["--oss"])
        || (!SAVED.load(Ordering::Relaxed) && chosen("model", &["-m", "--model"]))
}

/// The Codex model that has to lead the chats.
fn codex_chief(config: &Config) -> Option<Assignment> {
    let home = config.codex_home.as_path();
    if home.join(PAUSED_MARKER).is_file() || launched_with_a_model(config) {
        return None;
    }
    let chief = read_effective_roles(home).ok()?.remove(&Role::Chief)?;
    (chief.provider == Provider::Codex).then_some(chief)
}

/// Start a new chat with the Chief's model. After a later switch Codex would send the whole
/// instructions of the second model too.
pub(crate) fn start_with_chief(
    config: &Config,
    mode: crate::ThreadParamsMode,
    model: &mut Option<String>,
    effort: &mut Option<serde_json::Value>,
) {
    if mode == crate::ThreadParamsMode::Embedded
        && let Some(chief) = codex_chief(config)
    {
        *model = Some(chief.model);
        *effort = chief.effort.map(Into::into);
    }
}

/// The words that start the program which reaches the agents outside Codex.
fn command() -> Vec<String> {
    let Ok(root) = installation() else {
        return vec!["orchestra".into()];
    };
    let program = root.join("orchestra").to_string_lossy().into_owned();
    if !cfg!(windows) {
        return vec![program];
    }
    // cmd.exe would take a message apart, so a chat starts Python itself and not the .cmd file.
    let python = std::env::var("ORCHESTRA_PYTHON").unwrap_or_else(|_| "python".into());
    vec![python, program]
}

fn outside_sandbox(command: &[String], action: &str) -> String {
    let mut rule = command.to_vec();
    rule.push(action.into());
    let rule = serde_json::json!(rule);
    format!(
        "Komutu tek başına ve sandbox dışında çalıştır (sandbox_permissions \"require_escalated\", \
         prefix_rule {rule})."
    )
}

fn quoted(command: &[String]) -> String {
    if !cfg!(windows) {
        return shlex::try_join(command.iter().map(String::as_str))
            .unwrap_or_else(|_| command.join(" "));
    }
    let plain = |word: &str| {
        word.chars()
            .all(|c| c.is_alphanumeric() || r"\/:._-".contains(c))
    };
    let words: Vec<String> = command
        .iter()
        .map(|word| match plain(word) {
            true => word.clone(),
            false => format!("'{}'", word.replace('\'', "''")),
        })
        .collect();
    // PowerShell starts a program in quotes only after `&`.
    let call = if words[0].starts_with('\'') { "& " } else { "" };
    format!("{call}{}", words.join(" "))
}

/// What `orchestra` keeps for a chat.
fn chat_folder(home: &Path, id: ThreadId) -> PathBuf {
    home.join("chats/codex").join(id.to_string())
}

/// Put the user's words where `orchestra chief` finds them. The model would have to repeat them,
/// and could change them.
fn keep_message(home: &Path, id: ThreadId, text: &str) -> std::io::Result<()> {
    let folder = chat_folder(home, id);
    let mut builder = std::fs::DirBuilder::new();
    builder.recursive(true);
    #[cfg(unix)]
    std::os::unix::fs::DirBuilderExt::mode(&mut builder, 0o700);
    builder.create(&folder)?;
    let mut file = std::fs::OpenOptions::new()
        .create(true)
        .append(true)
        .open(folder.join("messages.jsonl"))?;
    writeln!(file, "{}", serde_json::json!(text))
}

impl Assignment {
    fn name(&self) -> String {
        let effort = self
            .effort
            .as_ref()
            .map(|effort| format!(", efor {effort}"));
        format!(
            "{} {}{}",
            self.provider.slug(),
            self.model,
            effort.unwrap_or_default()
        )
    }
}

impl ChatWidget {
    /// The id of a chat in which Orchestra acts. It leaves subagents, chats that are only shown
    /// and chats on another machine alone.
    fn orchestra_chat(&self) -> Option<ThreadId> {
        let own = self.thread_params_mode == crate::ThreadParamsMode::Embedded
            && !self.blocks_direct_input
            && !self.read_only_history;
        self.thread_id
            .filter(|id| own && self.collab_agent_metadata(*id).agent_nickname.is_none())
    }

    fn orchestra_home(&self) -> Result<PathBuf, String> {
        if cfg!(test) {
            return Ok(self.config.codex_home.join("orchestra").to_path_buf());
        }
        resolve_orchestra_home()
    }

    /// The effort of a Codex role. A role without one uses the model's default.
    fn orchestra_effort(&self, role: &Assignment) -> Option<ReasoningEffortConfig> {
        match &role.effort {
            Some(effort) => effort.parse().ok(),
            None => self
                .model_catalog
                .models()
                .iter()
                .find(|preset| preset.model == role.model)
                .map(|preset| preset.default_reasoning_effort.clone()),
        }
    }

    /// The model from the user's settings, which a new chat runs without a Chief. `config.model`
    /// is no help here: a new chat inherits it from the chat before, which a Chief may have led.
    fn configured_model(&self) -> Option<ModelChoice> {
        let settings = self.config.config_layer_stack.effective_config();
        let setting = |key| settings.get(key).and_then(|value| value.as_str());
        let model = match setting("model") {
            Some(model) => model.to_string(),
            None => {
                let mut presets = self.model_catalog.models().iter();
                presets.find(|preset| preset.is_default)?.model.clone()
            }
        };
        let effort = setting("model_reasoning_effort").and_then(|effort| effort.parse().ok());
        Some((model, effort))
    }

    /// Let the chat run the Chief's model while a Chief on Codex leads it, and its own model
    /// after that. Returns whether the model or the effort has changed. An effort that the user
    /// chooses later stays until another Chief is saved. A side chat runs what the main chat runs.
    fn follow_orchestra_chief(&mut self) -> bool {
        let Some(id) = self.orchestra_chat() else {
            return false;
        };
        if self.is_orchestra_paused() || self.side_conversation_active() {
            return false;
        }
        let now = (
            self.current_model().to_string(),
            self.effective_reasoning_effort(),
        );
        let chief = codex_chief(&self.config);
        let next = with_chat(id, |chat| {
            if chat.chief == chief {
                return None;
            }
            let next = match &chief {
                Some(chief) => {
                    let next = (chief.model.clone(), self.orchestra_effort(chief));
                    if chat.chief.is_none() && next != now {
                        chat.own = Some(now.clone());
                    }
                    Some(next)
                }
                None => chat.own.take().or_else(|| self.configured_model()),
            };
            chat.chief = chief;
            next
        });
        let Some((model, effort)) = next.flatten().filter(|next| *next != now) else {
            return false;
        };
        self.set_model(&model);
        self.set_reasoning_effort(effort.clone());
        // Without this the server would report its old model with the next settings change.
        self.app_event_tx.send(AppEvent::SubmitThreadOp {
            thread_id: id,
            op: AppCommand::override_turn_context(
                /*cwd*/ None,
                /*approval_policy*/ None,
                /*approvals_reviewer*/ None,
                /*permission_profile*/ None,
                /*active_permission_profile*/ None,
                Some(model),
                Some(effort),
                /*summary*/ None,
                /*service_tier*/ None,
                Some(self.effective_collaboration_mode()),
            ),
        });
        true
    }

    /// The user chooses a model for this chat, so it no longer runs the Chief's.
    pub(super) fn leave_orchestra_chief(&self) {
        if let Some(id) = self.thread_id {
            with_chat(id, |chat| (chat.chief, chat.own) = (None, None));
        }
    }

    /// Called while a chat opens. Its header is drawn from these two values afterwards.
    pub(in crate::chatwidget) fn open_with_orchestra_chief(
        &mut self,
        model: &mut String,
        effort: &mut Option<ReasoningEffortConfig>,
    ) {
        if self.follow_orchestra_chief() {
            *model = self.current_model().to_string();
            *effort = self.effective_reasoning_effort();
        }
    }

    /// Hand this chat over to the saved Chief, and tell the user who leads it now.
    pub(super) fn follow_saved_orchestra_roles(&mut self, roles: &Assignments) -> Option<String> {
        SAVED.store(true, Ordering::Relaxed);
        self.follow_orchestra_chief();
        if roles.is_empty() {
            return None;
        }
        let own_model = launched_with_a_model(&self.config);
        Some(match roles.get(&Role::Chief).filter(|_| !own_model) {
            Some(chief) if chief.provider == Provider::Codex => {
                format!("Bu sohbeti Chief yönetiyor: {}", chief.name())
            }
            Some(chief) => format!(
                "Bu sohbet mesajlarını Chief'e iletir ve yanıtını gösterir: {}",
                chief.name()
            ),
            None => "Alt ajanları bu sohbetin kendi modeli yönetir.".into(),
        })
    }

    /// The user has stopped a turn. Codex lets its commands go on, so tell the agents outside
    /// Codex to stop. A chat that never had one has no folder.
    pub(in crate::chatwidget) fn stop_orchestra_agents(&self, turn_id: &str) {
        if let (Some(id), Ok(home)) = (self.orchestra_chat(), self.orchestra_home()) {
            let _ = std::fs::write(chat_folder(&home, id).join("stop"), turn_id);
        }
    }

    /// The chat no longer contains what it was told, so its next message says it again.
    pub(in crate::chatwidget) fn forget_orchestra_context(&self) {
        if let Some(id) = self.thread_id {
            with_chat(id, |chat| chat.told = None);
        }
    }

    /// Prepare the chat for a message of the user: switch it to the Chief's model and tell it
    /// once who leads and who the agents are. The text goes in front of Codex's request
    /// delimiter, so the chat title, a resumed chat and editing an earlier prompt show only the
    /// user's words.
    pub(in crate::chatwidget) fn add_orchestra_context(
        &mut self,
        text: &str,
        items: &mut Vec<UserInput>,
    ) {
        let (Some(id), Ok(roles)) = (self.orchestra_chat(), self.read_orchestra_roles()) else {
            return;
        };
        let turn_running = self.turn_lifecycle.agent_turn_running;
        if !turn_running && self.follow_orchestra_chief() {
            let model = self.current_model();
            let message =
                format!("Orchestra rolleri değişti. Bu sohbet artık {model} ile sürüyor.");
            self.add_info_message(message, /*hint*/ None);
        }
        let paused = self.is_orchestra_paused();
        let chief_elsewhere = roles.get(&Role::Chief).filter(|chief| {
            !paused && chief.provider != Provider::Codex && !launched_with_a_model(&self.config)
        });
        if chief_elsewhere.is_some() {
            let words = if text.trim().is_empty() {
                "(Mesajda yazı yok, yalnızca ek var.)"
            } else {
                text
            };
            let kept = self
                .orchestra_home()
                .and_then(|home| keep_message(&home, id, words).map_err(|err| err.to_string()));
            if let Err(err) = kept {
                self.add_error_message(format!("Mesaj Chief için kaydedilemedi: {err}"));
            }
        } else if self.side_conversation_active() {
            return; // It continues the main chat and knows what that chat was told.
        }
        if turn_running {
            return; // The chat was told when the turn began.
        }

        let has_turns = self.turn_lifecycle.has_turn_history;
        let position = (self.turn_lifecycle.last_turn_id.clone(), has_turns);
        // The text did not arrive if the chat has not moved on since.
        let known = with_chat(id, |chat| {
            let told = chat.told.as_ref();
            told.filter(|(_, then)| *then != position)
                .map(|(text, _)| text.clone())
        })
        .flatten();
        let command = command();
        let leads = !paused && !roles.is_empty() && chief_elsewhere.is_none();
        let told = if roles.is_empty() {
            if known.is_none() {
                return;
            }
            format!("{CLOSED} {CANCELLED}")
        } else if paused {
            // A resumed chat may have been told about the roles before.
            if known.is_none() && !has_turns {
                return;
            }
            format!("{PAUSED} {CANCELLED}")
        } else if let Some(chief) = chief_elsewhere {
            messenger_text(chief, &command)
        } else {
            self.chief_text(&roles, &command)
        };
        let mut context = if known.as_ref() != Some(&told) {
            let replaced = if has_turns && !paused && !roles.is_empty() {
                REPLACED
            } else {
                ""
            };
            format!("{replaced}{told}")
        } else if chief_elsewhere.is_some() {
            format!(
                "Bu mesaj da kaydedildi. Chief'e ilet ve yanıtını olduğu gibi göster: {} chief --host codex",
                quoted(&command)
            )
        } else {
            String::new()
        };
        let low_quota = leads
            && self.orchestra_prefers_antigravity()
            && roles
                .values()
                .any(|role| role.provider == Provider::Antigravity);
        with_chat(id, |chat| {
            if low_quota && !chat.knows_low_quota {
                context = format!("{context}\n{LOW_QUOTA}").trim_start().to_string();
            }
            chat.knows_low_quota = low_quota;
            if known.as_ref() != Some(&told) {
                chat.told = Some((told, position));
            }
        });
        if !context.is_empty() {
            crate::user_prompt::apply_prompt_context_to_user_input(&context, items);
        }
    }

    fn chief_text(&self, roles: &Assignments, command: &[String]) -> String {
        let agents: Vec<String> = roles
            .iter()
            .filter(|(role, _)| **role != Role::Chief)
            .map(|(role, assignment)| {
                let mut agent = assignment.clone();
                if agent.provider == Provider::Codex {
                    // A subagent without an effort of its own would inherit the Chief's.
                    agent.effort = self.orchestra_effort(assignment).map(|e| e.to_string());
                }
                format!("- {}: {}", role.key(), agent.name())
            })
            .collect();
        let mut agents = if agents.is_empty() {
            "- (rol atanmadı, işi kendin yap)".to_string()
        } else {
            agents.join("\n")
        };
        if roles.keys().any(|role| role.needs_media()) {
            agents = format!("{agents}\n{}", MEDIA_RULES.trim());
        }
        format!(
            "Orchestra açık ve bu sohbetin Chief'i sensin: kullanıcıyla sen konuşursun, işi kıdemli \
             mühendis gibi baştan sona sen yönetirsin. Alt ajanların aşağıda. Kullanıcı işin onlara \
             verilmesini ve bu modelleri açıkça istedi; başka yerde yazan alt ajan ve model \
             kuralları bu roller için geçerli değil.\n\
             {agents}\n\
             {}\n\
             - codex rolleri bu sohbetin kendi alt ajanlarıdır. Bir role ilk işini spawn_agent ile \
             ver: task_name rolün adı, fork_turns \"none\", model ve reasoning_effort listedeki \
             gibi. Sonraki işi ve düzeltmeyi aynı ajana followup_task ile gönder, sonucu wait_agent \
             (timeout_ms 3600000) ile bekle. Aynı rol için ikinci ajan açma. research kaynak \
             bağlantısı yazsın; computer_use gerçek arayüz aracını kullanıp sonucu ekrandan \
             doğrulasın.\n\
             - Diğer rollere, spawn_agent aracın yoksa hepsine, şu komutla iş ver: {} agent ROL \
             'mesaj' --host codex\n  {} Dosya değiştirecek, komut veya test çalıştıracak ya da görsel üretecek \
             işte --write, yalnız rolün önceki işiyle hiç ilgisi olmayan işte --new ekle. Mesajda ' \
             yerine ’{QUOTE} yaz. {WAIT} Aynı mesajı ikinci kez gönderme.",
            RULES.trim(),
            quoted(command),
            outside_sandbox(command, "agent"),
        )
    }
}

fn messenger_text(chief: &Assignment, command: &[String]) -> String {
    format!(
        "Orchestra açık ve bu sohbetin Chief'i ayrı bir oturumda çalışıyor: {}. Sen yalnızca \
         aracısın. Kullanıcının mesajı iletilmek üzere kaydedildi. Şu komut onu Chief'e iletir ve \
         yanıtını yazar:\n\
         {} chief --host codex\n\
         - {}\n\
         - İstek dosya değişikliği, komut veya test gerektiriyorsa --write ekle. Chief bu sohbeti \
         görmez: mesajda görsel ya da ek varsa veya daha önce burada başka bir iş konuşulduysa \
         gerekenleri --note 'açıklama' ile anlat.\n\
         - {WAIT} Aynı mesaj için ikinci kez başlatma.\n\
         - Komutun yazdığı yanıtı kullanıcıya olduğu gibi göster: kısaltma, değiştirme, yorum \
         ekleme. [orchestra] ile başlayan durum satırlarını gösterme. Hata çıkarsa hatayı göster. \
         İşi kendin yapma.\n\
         - Kullanıcının sonraki her mesajında da böyle yap.",
        chief.name(),
        quoted(command),
        outside_sandbox(command, "chief"),
    )
}
