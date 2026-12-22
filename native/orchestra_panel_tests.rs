//! `/orchestra` panel: role-model screen, arrow navigation, Enter selection, Esc cancel and inline requests.

use super::*;
use crate::chatwidget::orchestra_panel::ORCHESTRA_PANEL_VIEW_ID;
use crate::chatwidget::orchestra_panel::OrchestraPanelEvent;
use pretty_assertions::assert_eq;

const REQUEST: &str = "Birincil kaynakları araştır";

fn orchestra_events(
    events: &mut tokio::sync::mpsc::UnboundedReceiver<AppEvent>,
) -> Vec<OrchestraPanelEvent> {
    std::iter::from_fn(|| events.try_recv().ok())
        .filter_map(|event| match event {
            AppEvent::OrchestraPanel(event) => Some(event),
            _ => None,
        })
        .collect()
}

fn submitted_texts(operations: &mut tokio::sync::mpsc::UnboundedReceiver<Op>) -> Vec<String> {
    std::iter::from_fn(|| operations.try_recv().ok())
        .filter_map(|operation| match operation {
            Op::UserTurn { items, .. } => Some(
                items
                    .into_iter()
                    .filter_map(|item| match item {
                        UserInput::Text { text, .. } => Some(text),
                        _ => None,
                    })
                    .collect::<String>(),
            ),
            _ => None,
        })
        .collect()
}

const ROLES: [&str; 8] = [
    "Chief",
    "Reasoning",
    "Execution",
    "Debugging",
    "Testing",
    "Research",
    "Image Generation",
    "Computer Use",
];

fn panel_is_open(chat: &ChatWidget) -> bool {
    let popup = render_bottom_popup(chat, /*width*/ 100);
    chat.active_view_is(ORCHESTRA_PANEL_VIEW_ID) && ROLES.iter().all(|role| popup.contains(role))
}

fn press_down(chat: &mut ChatWidget, times: usize) {
    for _ in 0..times {
        chat.handle_key_event(KeyEvent::from(KeyCode::Down));
    }
}

/// Item positions on the role screen: eight roles, then Kaydet.
const SAVE_DOWNS: usize = ROLES.len();

/// Type a command in the composer and press Enter once like a user.
fn submit_composer_command(chat: &mut ChatWidget, text: &str) {
    chat.restore_user_message_to_composer(text.into());
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
}

async fn chat_with_thread() -> (
    ChatWidget,
    tokio::sync::mpsc::UnboundedReceiver<AppEvent>,
    tokio::sync::mpsc::UnboundedReceiver<Op>,
) {
    let (mut chat, events, operations) = make_chatwidget_manual(/*model_override*/ None).await;
    chat.thread_id = Some(ThreadId::new());
    (chat, events, operations)
}

#[tokio::test]
async fn bare_orchestra_opens_assignment_screen_without_workflow_actions() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    submit_composer_command(&mut chat, "/orchestra");

    let popup = render_bottom_popup(&chat, /*width*/ 100);
    assert!(panel_is_open(&chat), "{popup}");
    assert!(popup.contains("Rol modelleri"), "{popup}");
    assert!(popup.contains("› 1. Chief"), "{popup}");
    assert!(popup.contains("Atanmadı"), "{popup}");
    assert!(popup.contains("Kaydet"), "{popup}");
    assert!(popup.contains("Research"), "{popup}");
    assert!(popup.contains("Image Generation"), "{popup}");
    assert!(!popup.contains("Plan oluştur"), "{popup}");
    assert!(!popup.contains("Planı önizle"), "{popup}");
    assert!(!popup.contains("Planı çalıştır"), "{popup}");
    assert_eq!(chat.bottom_pane.composer_text(), "");
    assert!(orchestra_events(&mut events).is_empty());
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn arrow_keys_move_between_roles_and_save_only() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    chat.open_orchestra_panel(None);
    press_down(&mut chat, 7);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("› 8. Computer Use"), "{popup}");
    press_down(&mut chat, 1);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("› 9. Kaydet"), "{popup}");
}

#[tokio::test]
async fn save_closes_panel_without_submitting_or_autostarting_work() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let selected = orchestra_events(&mut events);
    assert!(
        matches!(selected.as_slice(), [OrchestraPanelEvent::Save(_)]),
        "{selected:?}"
    );
    for event in selected {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(chat.no_modal_or_popup_active());
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn esc_closes_the_panel_and_returns_to_the_composer() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    submit_composer_command(&mut chat, "/orchestra");
    assert!(panel_is_open(&chat));

    chat.handle_key_event(KeyEvent::from(KeyCode::Esc));

    let cancelled = orchestra_events(&mut events);
    assert_eq!(
        cancelled,
        vec![OrchestraPanelEvent::Cancel { request: None }]
    );
    for event in cancelled {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(chat.no_modal_or_popup_active());
    assert!(!panel_is_open(&chat));
    assert_eq!(chat.bottom_pane.composer_text(), "");
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn esc_with_an_inline_request_restores_plain_text_for_normal_submission() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    chat.dispatch_command_with_args(SlashCommand::Orchestra, REQUEST.to_string(), Vec::new());
    assert!(panel_is_open(&chat));

    chat.handle_key_event(KeyEvent::from(KeyCode::Esc));
    let cancelled = orchestra_events(&mut events);
    assert_eq!(
        cancelled,
        vec![OrchestraPanelEvent::Cancel {
            request: Some(REQUEST.to_string()),
        }]
    );
    for event in cancelled {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(chat.no_modal_or_popup_active());
    assert_eq!(chat.bottom_pane.composer_text(), REQUEST);
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn slash_popup_and_inline_composer_input_open_panel_on_first_enter() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;

    chat.insert_str("/orchestra");
    assert!(!chat.no_modal_or_popup_active());
    assert!(!panel_is_open(&chat));

    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    assert!(panel_is_open(&chat));

    chat.handle_key_event(KeyEvent::from(KeyCode::Esc));
    for event in orchestra_events(&mut events) {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(!panel_is_open(&chat));
    assert!(chat.no_modal_or_popup_active());
    assert_eq!(chat.bottom_pane.composer_text(), "");

    chat.insert_str(&format!("/orchestra {REQUEST}"));
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));

    let popup = render_bottom_popup(&chat, /*width*/ 100);
    assert!(panel_is_open(&chat), "{popup}");
    assert!(popup.contains(&format!("İstek: {REQUEST}")), "{popup}");
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn role_selection_persists_effort_until_changed_or_cleared() {
    use crate::chatwidget::orchestra_panel::{CatalogModel, OrchestraPanelEvent as E, Provider};
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    let mut press = |chat: &mut ChatWidget, key| {
        chat.handle_key_event(KeyEvent::from(KeyCode::Char(key)));
        orchestra_events(&mut events).pop().expect("picker event")
    };
    chat.open_orchestra_panel(None);
    let E::Providers(draft, role) = press(&mut chat, '2') else {
        panic!("expected role")
    };
    let models: Vec<CatalogModel> =
        serde_json::from_str(r#"[{"model":"example","efforts":["medium","high"]}]"#).unwrap();
    chat.handle_orchestra_panel_event(E::Models(draft, role, Provider::Codex, models.into()));
    for key in ['1', '3', '9'] {
        let next = press(&mut chat, key);
        chat.handle_orchestra_panel_event(next);
    }
    assert_eq!(
        chat.orchestra_roles_json().as_deref(),
        Some(r#"{"reasoning":{"provider":"codex","model":"example","effort":"high"}}"#)
    );
    chat.open_orchestra_panel(None);
    assert!(render_bottom_popup(&chat, 100).contains("example"));
    for key in ['2', '3', '9'] {
        let next = press(&mut chat, key);
        chat.handle_orchestra_panel_event(next);
    }
    assert_eq!(chat.orchestra_roles_json(), None);
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn ordinary_prompt_carries_the_saved_profile_out_of_sight() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    let json = r#"{"testing":{"provider":"codex","model":"test-model","effort":"medium"}}"#;
    std::fs::write(
        chat.config.codex_home.join("orchestra-role-models.json"),
        json,
    )
    .unwrap();
    submit_composer_command(&mut chat, "Testleri çalıştır");
    let items = std::iter::from_fn(|| operations.try_recv().ok())
        .find_map(|op| match op {
            Op::UserTurn { items, .. } => Some(items),
            _ => None,
        })
        .unwrap();
    // The chat title, the resumed chat and editing an earlier prompt all use the visible part.
    let visible = ChatWidget::user_message_display_from_inputs(&items).message;
    assert_eq!(visible, "Testleri çalıştır");
    let [UserInput::Text { text, .. }] = items.as_slice() else {
        panic!("expected one text item, got {items:?}");
    };
    assert!(text.contains("yalnızca yönlendirme"));
    assert!(text.contains("Orkestra planı veya iş akışı başlatmaz"));
    assert!(text.contains(json));
}

#[tokio::test]
async fn image_generation_role_uses_snake_case_profile_key() {
    let (chat, _events, _operations) = chat_with_thread().await;
    std::fs::write(
        chat.config.codex_home.join("orchestra-role-models.json"),
        r#"{"image_generation":{"provider":"codex","model":"image-model"}}"#,
    )
    .unwrap();
    assert_eq!(
        chat.orchestra_roles_json().as_deref(),
        Some(r#"{"image_generation":{"provider":"codex","model":"image-model"}}"#)
    );
}

#[tokio::test]
async fn fallback_requires_fresh_five_hour_usage_above_75_percent() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    super::status_surface_previews::cache_rate_limit_snapshot(&mut chat);
    let mut snapshot = chat
        .rate_limit_snapshots_by_limit_id
        .remove("codex")
        .unwrap();
    let now = chrono::Local::now();
    for (usage, minutes, age, reset, expected) in [
        (75.0, 300, 0, 600, false),
        (75.1, 300, 0, 600, true),
        (99.0, 10080, 0, 600, false),
        (99.0, 300, 16, 600, false),
        (99.0, 300, 0, -1, false),
    ] {
        snapshot.captured_at = now - chrono::Duration::minutes(age);
        snapshot.primary = None;
        let window = snapshot.secondary.as_mut().unwrap();
        window.used_percent = usage;
        window.window_minutes = Some(minutes);
        window.resets_at_unix = Some(now.timestamp() + reset);
        chat.rate_limit_snapshots_by_limit_id
            .insert("codex".into(), snapshot.clone());
        assert_eq!(chat.orchestra_prefers_antigravity(), expected);
    }
}

#[tokio::test]
async fn model_selection_pauses_orchestra_until_saved_again_via_orchestra() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    let json = r#"{"testing":{"provider":"codex","model":"test-model","effort":"medium"}}"#;
    std::fs::write(
        chat.config.codex_home.join("orchestra-role-models.json"),
        json,
    )
    .unwrap();
    assert!(!chat.is_orchestra_paused());
    assert_eq!(chat.orchestra_roles_json().as_deref(), Some(json));

    chat.pause_orchestra_for_model_selection();
    assert!(chat.is_orchestra_paused());
    assert_eq!(chat.orchestra_roles_json(), None);

    // Earlier prompts still carry the roles, so every paused prompt has to cancel them.
    for prompt in ["Tek modelle devam et", "Bir adım daha"] {
        submit_composer_command(&mut chat, prompt);
        let texts = submitted_texts(&mut operations);
        assert_eq!(texts.len(), 1);
        let (visible, _) = crate::user_prompt::extract_prompt_request_with_offset(&texts[0]);
        assert_eq!(visible, prompt);
        assert!(texts[0].contains("Orkestra duraklatıldı"), "{texts:?}");
        assert!(texts[0].contains("artık geçerli değil"), "{texts:?}");
        assert!(!texts[0].contains("test-model"), "{texts:?}");
        chat.on_task_complete(None, /*completion*/ None, /*from_replay*/ false);
    }

    chat.open_orchestra_panel(None);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("duraklatıldı"), "{popup}");
    assert!(popup.contains("test-model"), "{popup}");

    // Cancelling with Esc keeps Orchestra paused.
    chat.handle_key_event(KeyEvent::from(KeyCode::Esc));
    for event in orchestra_events(&mut events) {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(chat.is_orchestra_paused());
    assert_eq!(chat.orchestra_roles_json(), None);

    // Re-opening /orchestra and selecting Kaydet re-enables Orchestra.
    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    for event in orchestra_events(&mut events) {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(!chat.is_orchestra_paused());
    assert_eq!(chat.orchestra_roles_json().as_deref(), Some(json));

    submit_composer_command(&mut chat, "Orkestra ile devam et");
    let texts = submitted_texts(&mut operations);
    assert_eq!(texts.len(), 1);
    assert!(texts[0].contains("Orkestra ile devam et"));
    assert!(texts[0].contains("yalnızca yönlendirme"));
    assert!(texts[0].contains(json));
    assert!(!texts[0].contains("duraklatıldı"));
}

#[tokio::test]
async fn model_selection_without_saved_roles_does_not_pause_orchestra() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    chat.pause_orchestra_for_model_selection();
    assert!(!chat.is_orchestra_paused());
    submit_composer_command(&mut chat, "Merhaba");
    assert_eq!(submitted_texts(&mut operations), vec!["Merhaba"]);
}

#[tokio::test]
async fn clearing_roles_cancels_them_only_in_chats_that_received_them() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    let (mut other, _other_events, mut other_operations) = chat_with_thread().await;
    let profile = chat.config.codex_home.join("orchestra-role-models.json");
    std::fs::write(&profile, r#"{"testing":{"provider":"codex","model":"t"}}"#).unwrap();
    submit_composer_command(&mut chat, "Rollerle başla");
    assert!(submitted_texts(&mut operations)[0].contains("yalnızca yönlendirme"));
    chat.on_task_complete(None, /*completion*/ None, /*from_replay*/ false);

    std::fs::write(&profile, "{}").unwrap();
    submit_composer_command(&mut chat, "Rolsüz devam et");
    let texts = submitted_texts(&mut operations);
    assert!(texts[0].contains("Orkestra kapatıldı"), "{texts:?}");

    submit_composer_command(&mut other, "Hiç rol görmedim");
    assert_eq!(
        submitted_texts(&mut other_operations),
        vec!["Hiç rol görmedim"]
    );
}

#[tokio::test]
async fn only_a_model_choice_pauses_orchestra() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    let profile = chat.config.codex_home.join("orchestra-role-models.json");
    std::fs::write(profile, r#"{"testing":{"provider":"codex","model":"t"}}"#).unwrap();
    let marker = chat.config.codex_home.join("orchestra-paused");
    let model = chat.current_model().to_string();
    let paused_by = |chat: &mut ChatWidget, event: AppEvent, from_picker| {
        chat.pause_orchestra_on_model_choice(&event, from_picker);
        std::fs::remove_file(&marker).is_ok()
    };
    let select = |model: &str, effort| AppEvent::SelectSessionModel {
        model: model.into(),
        effort,
        service_tier: None,
    };
    let high = Some(ReasoningEffortConfig::High);
    let persistent = Some(ReasoningEffortConfig::Persistent);

    chat.set_reasoning_effort(high.clone());
    // Choosing the model that is already active is still a choice.
    assert!(paused_by(&mut chat, select(&model, high.clone()), true));
    assert!(paused_by(&mut chat, select("other", high.clone()), true));
    assert!(paused_by(&mut chat, select("other", persistent.clone()), true));
    assert!(paused_by(&mut chat, AppEvent::UpdateModel("other".into()), true));
    let advanced = AppEvent::ApplyAdvancedReasoning {
        model: model.clone(),
        effort: ReasoningEffortConfig::High,
    };
    assert!(paused_by(&mut chat, advanced, false));

    // Codex itself, an effort change, `/persistent` and `/goal` do not choose a model.
    assert!(!paused_by(&mut chat, AppEvent::UpdateModel("other".into()), false));
    assert!(!paused_by(&mut chat, AppEvent::UpdateReasoningEffort(high.clone()), true));
    assert!(!paused_by(&mut chat, select(&model, persistent.clone()), true));
    chat.set_reasoning_effort(persistent);
    assert!(!paused_by(&mut chat, select(&model, high), true));
}

#[tokio::test]
async fn first_prompt_from_the_command_line_carries_saved_roles() {
    let (mut chat, _events, mut operations) = chat_with_thread().await;
    let json = r#"{"testing":{"provider":"codex","model":"t"}}"#;
    std::fs::write(
        chat.config.codex_home.join("orchestra-role-models.json"),
        json,
    )
    .unwrap();
    assert!(chat.submit_prompt("Testleri çalıştır".into(), UserMessageSource::StartupPrompt));
    let texts = submitted_texts(&mut operations);
    assert_eq!(texts.len(), 1);
    assert!(texts[0].contains(json), "{texts:?}");
}

#[cfg(unix)]
#[tokio::test]
async fn pausing_replaces_a_linked_marker_and_keeps_its_target() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    let home = chat.config.codex_home.clone();
    std::fs::write(
        home.join("orchestra-role-models.json"),
        r#"{"testing":{"provider":"codex","model":"t"}}"#,
    )
    .unwrap();
    let target = home.join("notes.txt");
    std::os::unix::fs::symlink(&target, home.join("orchestra-paused")).unwrap();
    chat.pause_orchestra_for_model_selection();
    assert!(chat.is_orchestra_paused());
    assert!(!target.exists());
}

#[tokio::test]
async fn files_saved_with_the_old_chef_key_are_read_as_chief() {
    use crate::chatwidget::orchestra_panel::load_benchmark_store;
    let (chat, _events, _operations) = chat_with_thread().await;
    let home = chat.config.codex_home.clone();
    let old = r#"{"chef":{"provider":"codex","model":"lead"}}"#;
    let new = old.replace("chef", "chief");
    std::fs::write(home.join("orchestra-role-models.json"), old).unwrap();
    assert_eq!(chat.orchestra_roles_json().as_deref(), Some(new.as_str()));

    let set = format!(
        r#"{{"version":1,"set":"quality","run_id":"r","created_at":"c","roles":{}}}"#,
        old.replace("lead", "set-lead")
    );
    std::fs::write(home.join("orchestra-active-set.json"), set).unwrap();
    let expected = new.replace("lead", "set-lead");
    assert_eq!(chat.orchestra_roles_json(), Some(expected));

    let store = home.join("benchmark-results.json");
    let profiles = format!(r#"{{"quality":{old},"token_savings":{{}},"economic":{{}}}}"#);
    std::fs::write(
        &store,
        format!(
            r#"{{"schema_version":"2.0","run_id":"r","created_at":"c","profiles":{profiles}}}"#
        ),
    )
    .unwrap();
    let loaded = load_benchmark_store(&store).unwrap();
    assert!(format!("{loaded:?}").contains("Chief"), "{loaded:?}");
}

#[tokio::test]
async fn opencode_is_enabled_only_for_execution_and_assigns_without_effort_step() {
    use crate::chatwidget::orchestra_panel::{CatalogModel, OrchestraPanelEvent as E, Provider};
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    let mut press = |chat: &mut ChatWidget, key| {
        chat.handle_key_event(KeyEvent::from(KeyCode::Char(key)));
        orchestra_events(&mut events).pop().expect("picker event")
    };

    // Reasoning role disables OpenCode CLI.
    chat.open_orchestra_panel(None);
    let providers_event = press(&mut chat, '2');
    chat.handle_orchestra_panel_event(providers_event);
    let reasoning_popup = render_bottom_popup(&chat, 100);
    assert!(
        reasoning_popup.contains("OpenCode CLI"),
        "{reasoning_popup}"
    );
    assert!(
        reasoning_popup.contains("OpenCode CLI yalnızca Execution rolü için kullanılır."),
        "{reasoning_popup}"
    );

    // Execution role enables both OpenCode CLI and Antigravity CLI.
    chat.open_orchestra_panel(None);
    let E::Providers(draft, role) = press(&mut chat, '3') else {
        panic!("expected execution role")
    };
    chat.handle_orchestra_panel_event(E::Providers(draft.clone(), role));
    let exec_popup = render_bottom_popup(&chat, 100);
    assert!(exec_popup.contains("OpenCode CLI"), "{exec_popup}");
    assert!(exec_popup.contains("Antigravity CLI"), "{exec_popup}");
    assert!(
        !exec_popup.contains("Codex CLI veya OpenCode CLI"),
        "{exec_popup}"
    );

    // Selecting an OpenCode model skips effort selection and returns directly to the role list.
    let models: Vec<CatalogModel> =
        serde_json::from_str(r#"[{"model":"opencode/big-pickle","efforts":[]}]"#).unwrap();
    chat.handle_orchestra_panel_event(E::Models(draft, role, Provider::OpenCode, models.into()));
    let assigned = press(&mut chat, '1');
    assert!(matches!(assigned, E::Roles(_)), "{assigned:?}");
    chat.handle_orchestra_panel_event(assigned);

    let role_popup = render_bottom_popup(&chat, 100);
    assert!(
        role_popup.contains("OpenCode CLI · opencode/big-pickle"),
        "{role_popup}"
    );
    assert!(
        !role_popup.contains("big-pickle · varsayılan"),
        "{role_popup}"
    );

    let save = press(&mut chat, '9');
    chat.handle_orchestra_panel_event(save);
    assert_eq!(
        chat.orchestra_roles_json().as_deref(),
        Some(r#"{"execution":{"provider":"opencode","model":"opencode/big-pickle"}}"#)
    );
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn invalid_opencode_profile_entries_are_rejected() {
    let (chat, _events, _operations) = chat_with_thread().await;
    let profile = chat.config.codex_home.join("orchestra-role-models.json");

    std::fs::write(
        &profile,
        r#"{"reasoning":{"provider":"opencode","model":"opencode/big-pickle"}}"#,
    )
    .unwrap();
    assert_eq!(chat.orchestra_roles_json(), None);

    std::fs::write(
        &profile,
        r#"{"execution":{"provider":"opencode","model":"opencode/big-pickle","effort":"high"}}"#,
    )
    .unwrap();
    assert_eq!(chat.orchestra_roles_json(), None);
}

#[tokio::test]
async fn chief_and_computer_use_route_work_without_starting_a_plan() {
    let (chat, _events, _operations) = chat_with_thread().await;
    let profile = chat.config.codex_home.join("orchestra-role-models.json");
    let json = r#"{"chief":{"provider":"codex","model":"lead"},"computer_use":{"provider":"codex","model":"ui"}}"#;
    std::fs::write(&profile, json).unwrap();
    let mut items = Vec::new();
    chat.add_orchestra_context("Arayüzü incele", &mut items);
    let [UserInput::Text { text, .. }] = items.as_slice() else {
        panic!("expected one routing instruction");
    };
    assert!(text.contains(json));
    assert!(text.contains("kıdemli mühendis"));
    assert!(text.contains("gerçek arayüz aracı"));
    let antigravity_json = json.replace("codex", "antigravity");
    std::fs::write(&profile, &antigravity_json).unwrap();
    assert_eq!(
        chat.orchestra_roles_json().as_deref(),
        Some(antigravity_json.as_str())
    );
    let mut agy_items = Vec::new();
    chat.add_orchestra_context("Arayüzü incele", &mut agy_items);
    let [UserInput::Text { text, .. }] = agy_items.as_slice() else {
        panic!("expected one routing instruction for antigravity");
    };
    assert!(text.contains(&antigravity_json));
    assert!(text.contains("kıdemli mühendis"));
    assert!(text.contains("gerçek arayüz aracı"));

    std::fs::write(profile, json.replace("codex", "opencode")).unwrap();
    assert_eq!(chat.orchestra_roles_json(), None);
}

#[tokio::test]
async fn every_role_allows_antigravity_in_provider_picker() {
    use crate::chatwidget::orchestra_panel::{OrchestraPanelEvent as E, Provider, Role};
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let mut press = |chat: &mut ChatWidget, key| {
        chat.handle_key_event(KeyEvent::from(KeyCode::Char(key)));
        orchestra_events(&mut events).pop().expect("picker event")
    };

    for (key, expected_role) in [
        ('1', Role::Chief),
        ('2', Role::Reasoning),
        ('3', Role::Execution),
        ('4', Role::Debugging),
        ('5', Role::Testing),
        ('6', Role::Research),
        ('7', Role::ImageGeneration),
        ('8', Role::ComputerUse),
    ] {
        chat.open_orchestra_panel(None);
        let providers_event = press(&mut chat, key);
        chat.handle_orchestra_panel_event(providers_event);
        let popup = render_bottom_popup(&chat, 100);
        assert!(popup.contains("Antigravity CLI"), "{popup}");
        assert!(!popup.contains("Bu rol Codex CLI gerektirir."), "{popup}");
        assert_eq!(
            popup.contains("OpenCode CLI yalnızca Execution rolü için kullanılır."),
            expected_role != Role::Execution,
            "{popup}"
        );

        let load_event = press(&mut chat, '2');
        assert!(
            matches!(load_event, E::Load(_, role, Provider::Antigravity) if role == expected_role),
            "{load_event:?}"
        );
    }
}

#[tokio::test]
async fn chief_is_saved_under_its_own_key_and_shows_role_guide() {
    use crate::chatwidget::orchestra_panel::Role;
    assert_eq!(serde_json::to_string(&Role::Chief).unwrap(), r#""chief""#);

    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let mut press = |chat: &mut ChatWidget, key| {
        chat.handle_key_event(KeyEvent::from(KeyCode::Char(key)));
        orchestra_events(&mut events).pop().expect("picker event")
    };

    chat.open_orchestra_panel(None);
    let providers_event = press(&mut chat, '1');
    chat.handle_orchestra_panel_event(providers_event);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Chief"), "{popup}");
    assert!(popup.contains("Astra/Carbon"), "{popup}");
    assert!(popup.contains("Neon"), "{popup}");

    chat.open_orchestra_panel(None);
    let providers_event = press(&mut chat, '7');
    chat.handle_orchestra_panel_event(providers_event);
    let image_popup = render_bottom_popup(&chat, 100);
    assert!(
        image_popup.contains("görsel üretim aracını kontrol et"),
        "{image_popup}"
    );
}

#[path = "orchestra_panel_sets_tests.rs"]
mod orchestra_panel_sets_tests;
