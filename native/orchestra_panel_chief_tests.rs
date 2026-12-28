//! The Chief leads a chat with its own model, or gets the user's messages when it runs elsewhere.

use super::*;
use crate::chatwidget::orchestra_panel::{start_with_chief, started_with};
use codex_config::{ConfigLayerEntry, ConfigLayerSource, ConfigLayerStack};
use pretty_assertions::assert_eq;

const CODEX_CHIEF: &str =
    r#""chief":{"provider":"codex","model":"gpt-6.3-astra","effort":"high"}"#;
const AGY_CHIEF: &str = r#""chief":{"provider":"antigravity","model":"gemini-4-neon-xhigh"}"#;
const AGENTS: &str = r#""testing":{"provider":"codex","model":"gpt-6-luna"},"debugging":{"provider":"antigravity","model":"gemini-4-neon-high"}"#;
/// The model of a chat that no Chief leads.
const USUAL_MODEL: &str = "gpt-5.6-sol";

type Events = tokio::sync::mpsc::UnboundedReceiver<AppEvent>;
type Operations = tokio::sync::mpsc::UnboundedReceiver<Op>;

fn save_roles(chat: &ChatWidget, roles: &[&str]) {
    let profile = chat.config.codex_home.join("orchestra-role-models.json");
    std::fs::write(profile, format!("{{{}}}", roles.join(","))).unwrap();
}

/// What the model gets with a message. The user sees only their own words.
struct Sent {
    hidden: String,
    words: String,
    model: String,
    effort: Option<ReasoningEffortConfig>,
}

fn sent(operations: &mut Operations) -> Sent {
    let (items, model, effort) = std::iter::from_fn(|| operations.try_recv().ok())
        .find_map(|operation| match operation {
            Op::UserTurn {
                items,
                model,
                effort,
                ..
            } => Some((items, model, effort)),
            _ => None,
        })
        .expect("a message");
    let [UserInput::Text { text, .. }] = items.as_slice() else {
        panic!("expected one text item, got {items:?}");
    };
    let hidden = text.rsplit_once("## My request for Codex:");
    Sent {
        hidden: hidden.map_or_else(String::new, |(before, _)| before.to_string()),
        // The chat title, a resumed chat and editing an earlier prompt use this part.
        words: ChatWidget::user_message_display_from_inputs(&items).message,
        model,
        effort,
    }
}

fn send(chat: &mut ChatWidget, operations: &mut Operations, words: &str) -> Sent {
    submit_composer_command(chat, words);
    let sent = sent(operations);
    assert_eq!(sent.words, words);
    sent
}

fn finish_turn(chat: &mut ChatWidget, id: &str) {
    handle_turn_started(chat, id);
    handle_turn_completed(chat, id, /*duration_ms*/ None);
}

/// Choose a single model as the user does with `/model`.
fn choose_model(chat: &mut ChatWidget, model: &str) {
    chat.pause_orchestra_for_model_selection();
    chat.set_model(model);
}

/// Open the panel and save the roles that it shows.
fn save_in_panel(chat: &mut ChatWidget, events: &mut Events) {
    chat.open_orchestra_panel(None);
    let save = press_save(chat, events);
    chat.handle_orchestra_panel_event(save);
}

/// Where `orchestra` keeps what belongs to the chat.
fn chat_folder(chat: &ChatWidget) -> std::path::PathBuf {
    let chats = chat.config.codex_home.join("orchestra/chats/codex");
    chats.join(chat.thread_id.unwrap().to_string()).to_path_buf()
}

fn notices(events: &mut Events) -> String {
    let cells = drain_insert_history_transcript(events);
    cells.iter().map(|cell| lines_to_single_string(cell)).collect()
}

#[tokio::test]
async fn a_codex_chief_leads_the_chat_with_its_own_model() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[CODEX_CHIEF, AGENTS]);
    let first = send(&mut chat, &mut operations, "Testleri düzelt");
    assert_eq!(first.model, "gpt-6.3-astra");
    assert_eq!(first.effort, Some(ReasoningEffortConfig::High));
    for part in [
        "bu sohbetin Chief'i sensin",
        // Codex tells the model to start agents only when the user asks for them.
        "Kullanıcı işin onlara verilmesini ve bu modelleri açıkça istedi",
        // The effort is the model's default. Without one the agent would run with the Chief's.
        "- testing: codex gpt-6-luna, efor medium\n",
        "- debugging: antigravity gemini-4-neon-high\n",
        include_str!("../orchestra_chief_rules.md").trim(),
        "spawn_agent",
        "orchestra agent ROL 'mesaj' --host codex",
        r#"prefix_rule ["orchestra","agent"]"#,
        r#"// @exec: {"yield_time_ms": 3600000}"#,
    ] {
        assert!(first.hidden.contains(part), "{part}: {}", first.hidden);
    }
    assert!(!first.hidden.contains("- chief:"), "{}", first.hidden);
    // The server has to know the model too, or its next settings notice would bring back the old one.
    let told_server = std::iter::from_fn(|| events.try_recv().ok()).any(|event| {
        matches!(event, AppEvent::SubmitThreadOp { op: Op::OverrideTurnContext { model: Some(model), .. }, .. }
            if model == "gpt-6.3-astra")
    });
    assert!(told_server);

    // Only the first message carries the text, and the user may still change the effort.
    finish_turn(&mut chat, "turn-1");
    chat.set_reasoning_effort(Some(ReasoningEffortConfig::Low));
    let second = send(&mut chat, &mut operations, "Devam et");
    assert_eq!(second.hidden, "");
    assert_eq!(second.model, "gpt-6.3-astra");
    assert_eq!(second.effort, Some(ReasoningEffortConfig::Low));
}

#[tokio::test]
async fn the_rules_for_listeners_are_told_only_when_one_has_a_model() {
    let rules = include_str!("../orchestra_media_rules.md").trim();
    let sound = r#""sound_engineer":{"provider":"antigravity","model":"gemini-4-neon-high"}"#;
    let video = r#""video_engineer":{"provider":"antigravity","model":"gemini-4-neon-high"}"#;
    for (roles, told) in [(AGENTS, false), (sound, true), (video, true)] {
        let (mut chat, _events, mut operations) = chat_with_thread().await;
        save_roles(&chat, &[CODEX_CHIEF, roles]);
        let hidden = send(&mut chat, &mut operations, "Başla").hidden;
        assert_eq!(hidden.contains(rules), told, "{hidden}");
    }
}

#[tokio::test]
async fn a_chat_without_a_chief_leads_with_its_own_model() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[AGENTS]);
    // The first prompt of `codex "..."` takes the same way.
    assert!(chat.submit_prompt("Testleri çalıştır".into(), UserMessageSource::StartupPrompt));
    let first = sent(&mut operations);
    assert_eq!(first.model, USUAL_MODEL);
    assert!(first.hidden.contains("Chief'i sensin"), "{}", first.hidden);
}

#[tokio::test]
async fn the_chat_is_told_again_only_when_it_no_longer_knows() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    let mut told = |chat: &mut ChatWidget| {
        let hidden = send(chat, &mut operations, "Devam et").hidden;
        chat.on_task_complete(None, /*completion*/ None, /*from_replay*/ false);
        hidden
    };
    save_roles(&chat, &[CODEX_CHIEF, AGENTS]);
    assert!(told(&mut chat).contains("Chief'i sensin"));
    // No turn began, so the message did not reach the model.
    assert!(told(&mut chat).contains("Chief'i sensin"));
    finish_turn(&mut chat, "turn-1");
    assert_eq!(told(&mut chat), "");
    finish_turn(&mut chat, "turn-2");

    // Codex forgets the newest turn when a chat is opened again, and shows old summaries.
    chat.turn_lifecycle.last_turn_id = None;
    chat.on_context_compaction_completed("old", /*from_replay*/ true);
    assert_eq!(told(&mut chat), "");
    finish_turn(&mut chat, "turn-3");

    chat.on_context_compaction_completed("new", /*from_replay*/ false);
    assert!(told(&mut chat).contains("Chief'i sensin"));
    finish_turn(&mut chat, "turn-4");
    chat.reset_after_prompt_revert(/*rollout_path*/ None, &[]);
    assert!(told(&mut chat).starts_with("Orchestra açık"));
    finish_turn(&mut chat, "turn-5");

    save_roles(&chat, &[CODEX_CHIEF]);
    let changed = told(&mut chat);
    assert!(changed.starts_with("Bu sohbetteki önceki Orchestra talimatlarının yerine"));
    assert!(changed.contains("rol atanmadı"), "{changed}");
}

#[tokio::test]
async fn a_chief_on_another_tool_gets_every_message() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[AGY_CHIEF, AGENTS]);
    let folder = chat_folder(&chat);
    let words = "Kullanıcının \"tırnaklı\" isteği: it's\nikinci satır";
    let first = send(&mut chat, &mut operations, words);
    assert_eq!(first.model, USUAL_MODEL);
    for part in [
        "antigravity gemini-4-neon-xhigh",
        "Sen yalnızca aracısın",
        "\norchestra chief --host codex\n",
        r#"prefix_rule ["orchestra","chief"]"#,
        r#"// @exec: {"yield_time_ms": 3600000}"#,
    ] {
        assert!(first.hidden.contains(part), "{part}: {}", first.hidden);
    }
    // A message during a turn is passed on after it. The chat was told what to do already.
    handle_turn_started(&mut chat, "turn-1");
    assert_eq!(send(&mut chat, &mut operations, "Bir de şunu ekle").hidden, "");
    handle_turn_completed(&mut chat, "turn-1", /*duration_ms*/ None);
    let next = send(&mut chat, &mut operations, "Bitti mi").hidden;
    assert!(next.trim_end().ends_with("göster: orchestra chief --host codex"), "{next}");
    assert!(!next.contains("aracısın"), "{next}");

    let kept = std::fs::read_to_string(folder.join("messages.jsonl")).unwrap();
    let kept: Vec<String> = kept
        .lines()
        .map(|line| serde_json::from_str(line).unwrap())
        .collect();
    assert_eq!(kept, [words, "Bir de şunu ekle", "Bitti mi"]);
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let mode = std::fs::metadata(&folder).unwrap().permissions().mode();
        assert_eq!(mode & 0o777, 0o700, "other users could read the messages");
    }
}

#[tokio::test]
async fn stopping_a_turn_stops_the_agents_outside_codex() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    let folder = chat_folder(&chat);
    let stopped = || std::fs::read_to_string(folder.join("stop")).ok();
    let stop = |chat: &mut ChatWidget, id: &str| {
        handle_turn_started(chat, id);
        handle_turn_interrupted(chat, id);
    };
    stop(&mut chat, "turn-1");
    assert!(!folder.exists(), "no agent has worked for this chat");

    std::fs::create_dir_all(&folder).unwrap();
    finish_turn(&mut chat, "turn-2");
    assert_eq!(stopped(), None);
    stop(&mut chat, "turn-3");
    assert_eq!(stopped().as_deref(), Some("turn-3"));

    // A chat that is opened again shows its old turns.
    let old = TurnCompletedNotification {
        thread_id: chat.thread_id.unwrap().to_string(),
        turn: app_server_turn(
            "turn-4",
            AppServerTurnStatus::Interrupted,
            /*duration_ms*/ None,
            /*error*/ None,
        ),
    };
    let old = ServerNotification::TurnCompleted(old);
    chat.handle_server_notification(old, Some(ReplayKind::ThreadSnapshot));
    assert_eq!(stopped().as_deref(), Some("turn-3"));
}

#[tokio::test]
async fn the_chat_gets_its_own_model_back_when_the_codex_chief_leaves() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[CODEX_CHIEF]);
    assert_eq!(send(&mut chat, &mut operations, "Başla").model, "gpt-6.3-astra");
    finish_turn(&mut chat, "turn-1");
    notices(&mut events);

    save_roles(&chat, &[AGY_CHIEF]);
    assert_eq!(send(&mut chat, &mut operations, "Devam et").model, USUAL_MODEL);
    let notice = notices(&mut events);
    assert!(notice.contains("Bu sohbet artık gpt-5.6-sol ile sürüyor"), "{notice}");

    // A chat that was started with the Chief's model gets the one from the user's settings.
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    let settings = toml::from_str("model = 'gpt-6-luna'\nmodel_reasoning_effort = 'low'").unwrap();
    let file = chat.config.codex_home.join("config.toml");
    let layers = ConfigLayerStack::default().with_user_config(&file, settings);
    chat.config.config_layer_stack = layers.unwrap();
    save_roles(&chat, &[CODEX_CHIEF]);
    chat.set_model("gpt-6.3-astra");
    chat.set_reasoning_effort(Some(ReasoningEffortConfig::High));
    send(&mut chat, &mut operations, "Başla");
    finish_turn(&mut chat, "turn-1");
    save_roles(&chat, &[AGY_CHIEF]);
    let next = send(&mut chat, &mut operations, "Devam et");
    assert_eq!(next.model, "gpt-6-luna");
    assert_eq!(next.effort, Some(ReasoningEffortConfig::Low));
}

#[tokio::test]
async fn choosing_a_single_model_ends_the_roles_once() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[CODEX_CHIEF, AGENTS]);
    send(&mut chat, &mut operations, "Başla");
    finish_turn(&mut chat, "turn-1");

    choose_model(&mut chat, "gpt-6-luna");
    let paused = send(&mut chat, &mut operations, "Tek modelle devam et");
    assert_eq!(paused.model, "gpt-6-luna");
    assert!(paused.hidden.contains("Orchestra duraklatıldı"), "{}", paused.hidden);
    assert!(paused.hidden.contains("artık geçerli değil"), "{}", paused.hidden);
    assert!(!paused.hidden.contains("gemini"), "{}", paused.hidden);
    finish_turn(&mut chat, "turn-2");
    assert_eq!(send(&mut chat, &mut operations, "Bir adım daha").hidden, "");

    // A new chat never heard of the roles.
    let (mut fresh, _events, mut operations) = chat_with_thread().await;
    save_roles(&fresh, &[CODEX_CHIEF, AGENTS]);
    fresh.pause_orchestra_for_model_selection();
    let first = send(&mut fresh, &mut operations, "Merhaba");
    assert_eq!((first.hidden.as_str(), first.model.as_str()), ("", USUAL_MODEL));
}

#[tokio::test]
async fn saving_the_roles_right_after_a_model_choice_brings_the_chief_back() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[CODEX_CHIEF]);
    send(&mut chat, &mut operations, "Başla");
    finish_turn(&mut chat, "turn-1");
    choose_model(&mut chat, "gpt-6-luna");
    save_in_panel(&mut chat, &mut events);
    assert_eq!(chat.current_model(), "gpt-6.3-astra");

    // For a Chief on another tool the chat keeps the model that the user has chosen.
    choose_model(&mut chat, "gpt-6-luna");
    save_roles(&chat, &[AGY_CHIEF]);
    save_in_panel(&mut chat, &mut events);
    assert_eq!(chat.current_model(), "gpt-6-luna");
}

#[tokio::test]
async fn clearing_roles_cancels_them_only_in_chats_that_know_them() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[AGENTS]);
    send(&mut chat, &mut operations, "Rollerle başla");
    finish_turn(&mut chat, "turn-1");
    save_roles(&chat, &[]);
    let cleared = send(&mut chat, &mut operations, "Rolsüz devam et").hidden;
    assert!(cleared.contains("Orchestra kapatıldı"), "{cleared}");
    finish_turn(&mut chat, "turn-2");
    assert_eq!(send(&mut chat, &mut operations, "Devam et").hidden, "");

    let (mut other, _events, mut operations) = chat_with_thread().await;
    finish_turn(&mut other, "turn-1");
    assert_eq!(send(&mut other, &mut operations, "Hiç rol görmedim").hidden, "");
}

#[tokio::test]
async fn subagents_and_side_chats_are_left_alone() {
    let (mut agent, _events, _operations) = chat_with_thread().await;
    save_roles(&agent, &[CODEX_CHIEF, AGENTS]);
    let open = |chat: &mut ChatWidget| {
        let (mut model, mut effort) = (USUAL_MODEL.to_string(), None);
        chat.open_with_orchestra_chief(&mut model, &mut effort);
        (model, effort)
    };
    let id = agent.thread_id.unwrap();
    agent.set_collab_agent_metadata(id, Some("testing".into()), /*agent_role*/ None);
    let mut items = Vec::new();
    agent.add_orchestra_context("Merhaba", &mut items);
    assert!(items.is_empty(), "{items:?}");
    assert_eq!(open(&mut agent), (USUAL_MODEL.to_string(), None));

    let (mut owned, _events, _operations) = chat_with_thread().await;
    save_roles(&owned, &[CODEX_CHIEF, AGENTS]);
    owned.set_parent_owned_thread();
    assert_eq!(open(&mut owned), (USUAL_MODEL.to_string(), None));

    // A side chat continues the main chat, which knows its agents.
    let (mut side, _events, _operations) = chat_with_thread().await;
    save_roles(&side, &[CODEX_CHIEF, AGENTS]);
    side.set_side_conversation_active(/*active*/ true);
    let mut items = Vec::new();
    side.add_orchestra_context("Bu ne demek", &mut items);
    assert!(items.is_empty(), "{items:?}");
    assert_eq!(side.current_model(), USUAL_MODEL);
}

#[tokio::test]
async fn a_chat_opens_with_the_model_of_a_codex_chief() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    let (mut fresh, _events, _operations) = chat_with_thread().await;
    let start = |chat: &ChatWidget, mode| {
        let (mut model, mut effort) = (None, Some("low".into()));
        start_with_chief(&chat.config, mode, &mut model, &mut effort);
        (model, effort)
    };
    let unchanged = (None, Some(serde_json::json!("low")));
    let local = crate::ThreadParamsMode::Embedded;
    assert_eq!(start(&chat, local), unchanged);
    save_roles(&chat, &[AGY_CHIEF]);
    assert_eq!(start(&chat, local), unchanged);
    save_roles(&chat, &[CODEX_CHIEF]);
    assert_eq!(start(&chat, crate::ThreadParamsMode::Remote), unchanged);
    let chief = (Some("gpt-6.3-astra".to_string()), Some("high".into()));
    assert_eq!(start(&chat, local), chief);

    // An old chat is switched when it opens, before its header is drawn.
    let (mut model, mut effort) = (USUAL_MODEL.to_string(), None);
    chat.open_with_orchestra_chief(&mut model, &mut effort);
    assert_eq!(model, "gpt-6.3-astra");
    assert_eq!(effort, Some(ReasoningEffortConfig::High));
    assert_eq!(chat.current_model(), "gpt-6.3-astra");

    chat.pause_orchestra_for_model_selection();
    assert_eq!(start(&chat, local), unchanged);
    save_roles(&fresh, &[CODEX_CHIEF]);
    assert_eq!(start(&fresh, local), chief);
    // The provider that Codex was started with does not have the Chief's model.
    let flags = toml::from_str("model_provider = 'local'").unwrap();
    let flags = vec![ConfigLayerEntry::new(ConfigLayerSource::SessionFlags, flags)];
    let layers = ConfigLayerStack::new(flags, Default::default(), Default::default());
    fresh.config.config_layer_stack = layers.unwrap();
    assert_eq!(start(&fresh, local), unchanged);
}

#[tokio::test]
async fn saving_roles_hands_the_open_chat_over() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    for (roles, model, notice) in [
        (CODEX_CHIEF, "gpt-6.3-astra", "Bu sohbeti Chief yönetiyor: codex gpt-6.3-astra, efor high"),
        (AGY_CHIEF, USUAL_MODEL, "Bu sohbet mesajlarını Chief'e iletir"),
        (AGENTS, USUAL_MODEL, "Alt ajanları bu sohbetin kendi modeli yönetir"),
    ] {
        save_roles(&chat, &[roles]);
        save_in_panel(&mut chat, &mut events);
        assert_eq!(chat.current_model(), model, "{roles}");
        let shown = notices(&mut events).replace('\n', " ");
        let shown = shown.split_whitespace().collect::<Vec<_>>().join(" ");
        assert!(shown.contains(notice), "{shown}");
    }
}

#[tokio::test]
async fn a_low_codex_quota_is_mentioned_once() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    save_roles(&chat, &[CODEX_CHIEF, AGENTS]);
    super::status_surface_previews::cache_rate_limit_snapshot(&mut chat);
    let quota = chat.rate_limit_snapshots_by_limit_id.get_mut("codex").unwrap();
    let window = quota.secondary.as_mut().unwrap();
    window.used_percent = 90.0;
    window.window_minutes = Some(300);
    let first = send(&mut chat, &mut operations, "Başla").hidden;
    assert!(first.contains("5 saatlik kotası azaldı"), "{first}");
    finish_turn(&mut chat, "turn-1");
    assert_eq!(send(&mut chat, &mut operations, "Devam et").hidden, "");
}

#[test]
fn a_model_chosen_at_the_start_is_recognised() {
    let started = |words: &str| {
        let args = words.split(' ').map(str::to_string);
        started_with(args, &["-m", "--model"])
    };
    for words in ["codex -m x", "codex -mx", "codex --model x", "codex resume --last --model=x"] {
        assert!(started(words), "{words}");
    }
    for words in ["codex", "codex -C -- -m", "codex resume --last"] {
        assert!(!started(words), "{words}");
    }
}
