//! Tests for offline benchmark set preview, active-set overlay persistence, and manual fallback.

use super::*;
use crate::chatwidget::orchestra_panel::ACTIVE_SET_FILE;
use crate::chatwidget::orchestra_panel::BenchmarkSetKind;
use crate::chatwidget::orchestra_panel::CatalogModel;
use crate::chatwidget::orchestra_panel::OrchestraPanelEvent as E;
use crate::chatwidget::orchestra_panel::Provider;
use pretty_assertions::assert_eq;

const MANUAL_PROFILE_JSON: &str = r#"{"testing":{"provider":"codex","model":"manual-test","effort":"medium"},"research":{"provider":"antigravity","model":"manual-research"}}"#;
const BENCHMARK_V2_JSON: &str = r#"{
  "schema_version": "2.0",
  "run_id": "run-1",
  "created_at": "2026-12-21T10:00:00Z",
  "profiles": {
    "quality": {
      "reasoning": {"provider": "codex", "model": "q-reason", "effort": "high"},
      "testing": {"provider": "codex", "model": "q-test", "effort": "medium"}
    },
    "token_savings": {
      "execution": {"provider": "opencode", "model": "opencode/fast"}
    },
    "economic": {
      "debugging": {"provider": "antigravity", "model": "e-debug"}
    }
  }
}"#;

fn press_char(
    chat: &mut ChatWidget,
    events: &mut tokio::sync::mpsc::UnboundedReceiver<AppEvent>,
    key: char,
) -> E {
    chat.handle_key_event(KeyEvent::from(KeyCode::Char(key)));
    orchestra_events(events).pop().expect("picker event")
}

fn benchmark_path(dir: &std::path::Path) -> std::path::PathBuf {
    dir.join("benchmark-results.json")
}

#[tokio::test]
async fn sets_saved_before_the_listening_roles_still_load() {
    use crate::chatwidget::orchestra_panel::load_benchmark_store;
    let store_dir = tempfile::tempdir().unwrap();
    let store_file = benchmark_path(store_dir.path());
    let mut data: serde_json::Value = serde_json::from_str(BENCHMARK_V2_JSON).unwrap();
    data["omitted_roles"] = serde_json::json!({
        "quality": [], "token_savings": [], "economic": [],
        "optimized": ["research", "image_generation", "computer_use"]
    });
    data["profiles"]["optimized"] = serde_json::json!({
        "testing": {"provider": "codex", "model": "o-test"}
    });
    std::fs::write(&store_file, data.to_string()).unwrap();
    let loaded = load_benchmark_store(&store_file).unwrap();
    assert!(format!("{loaded:?}").contains("o-test"), "{loaded:?}");
}

#[tokio::test]
async fn sets_row_is_appended_after_save_preserving_order() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS);
    assert_selected(&chat, "Kaydet");
    press_down(&mut chat, 1);
    let popup = render_bottom_popup(&chat, 100);
    assert!(
        popup.lines().any(
            |line| line.trim_start().starts_with('›') && line.contains("Kayıtlı model setleri")
        ),
        "{popup}"
    );
    assert!(
        popup.find("Kaydet").unwrap() < popup.find("Kayıtlı model setleri").unwrap(),
        "{popup}"
    );
    assert!(!popup.contains("Plan oluştur"), "{popup}");
}

#[tokio::test]
async fn optimized_set_previews_tool_role_and_saves_only_the_overlay() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();

    let store_dir = tempfile::tempdir().unwrap();
    let store_file = benchmark_path(store_dir.path());
    let mut data: serde_json::Value = serde_json::from_str(BENCHMARK_V2_JSON).unwrap();
    data["profiles"]["optimized"] = serde_json::json!({
        "computer_use": {"provider": "codex", "model": "balanced-ui", "effort": "medium"}
    });
    std::fs::write(&store_file, data.to_string()).unwrap();
    let store = crate::chatwidget::orchestra_panel::load_benchmark_store(&store_file).unwrap();

    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    chat.bottom_pane
        .show_selection_view(crate::chatwidget::orchestra_panel::sets_picker(
            draft,
            Ok(store),
        ));
    assert!(render_bottom_popup(&chat, 100).contains("Optimize"));
    let selected = press_char(&mut chat, &mut events, '4');
    assert!(matches!(
        selected,
        E::SelectSet {
            kind: BenchmarkSetKind::Optimized,
            ..
        }
    ));
    chat.handle_orchestra_panel_event(selected);
    let preview = render_bottom_popup(&chat, 100);
    assert!(preview.contains("Set: Optimize (run-1)"), "{preview}");
    assert!(preview.contains("balanced-ui"), "{preview}");
    assert!(!overlay_path.exists());
    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);
    let overlay: serde_json::Value =
        serde_json::from_slice(&std::fs::read(overlay_path).unwrap()).unwrap();
    assert_eq!(overlay["set"], "optimized");
    assert_eq!(overlay["roles"]["computer_use"]["model"], "balanced-ui");
    assert_eq!(
        std::fs::read_to_string(manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
}

#[tokio::test]
async fn set_selection_previews_with_manual_merge_and_save_writes_only_overlay() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();

    let store_dir = tempfile::tempdir().unwrap();
    let store_file = benchmark_path(store_dir.path());
    std::fs::write(&store_file, BENCHMARK_V2_JSON).unwrap();
    let store = crate::chatwidget::orchestra_panel::load_benchmark_store(&store_file).unwrap();

    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    chat.bottom_pane
        .show_selection_view(crate::chatwidget::orchestra_panel::sets_picker(
            draft,
            Ok(store.clone()),
        ));
    let select = press_char(&mut chat, &mut events, '1');
    assert!(
        matches!(
            &select,
            E::SelectSet {
                kind: BenchmarkSetKind::Quality,
                ..
            }
        ),
        "{select:?}"
    );
    chat.handle_orchestra_panel_event(select);

    // Selecting a set previews merged roles without touching disk yet.
    assert!(!overlay_path.exists());
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("q-reason"), "{popup}");
    assert!(popup.contains("q-test"), "{popup}");
    assert!(popup.contains("manual-research"), "{popup}");
    assert!(popup.contains("Set: Kalite (run-1)"), "{popup}");

    // Every role stays editable while previewing a set.
    let E::Providers(draft, role) = press_char(&mut chat, &mut events, '5') else {
        panic!("expected testing role");
    };
    let models: Vec<CatalogModel> =
        serde_json::from_str(r#"[{"model":"edited-test","efforts":["low"]}]"#).unwrap();
    chat.handle_orchestra_panel_event(E::Models(draft, role, Provider::Codex, models.into()));
    for key in ['1', '2'] {
        let next = press_char(&mut chat, &mut events, key);
        chat.handle_orchestra_panel_event(next);
    }
    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);

    // Saving writes only the active-set snapshot and preserves the manual file untouched.
    assert!(overlay_path.exists());
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
    let effective = chat.orchestra_roles_json().unwrap();
    assert!(effective.contains("q-reason"), "{effective}");
    assert!(effective.contains("edited-test"), "{effective}");
    assert!(effective.contains("manual-research"), "{effective}");
    assert!(!effective.contains("manual-test"), "{effective}");

    // Refreshing benchmark results does not change the saved active snapshot.
    std::fs::write(
        &store_file,
        BENCHMARK_V2_JSON
            .replace("run-1", "run-2")
            .replace("q-reason", "new-reason"),
    )
    .unwrap();
    let after_refresh = chat.orchestra_roles_json().unwrap();
    assert!(after_refresh.contains("q-reason"), "{after_refresh}");
    assert!(!after_refresh.contains("new-reason"), "{after_refresh}");
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn manual_selection_and_save_restores_manual_profile_and_removes_overlay() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();
    std::fs::write(
        &overlay_path,
        r#"{"version":1,"set":"quality","run_id":"run-1","created_at":"2026-12-21T10:00:00Z","roles":{"reasoning":{"provider":"codex","model":"q-reason"}}}"#,
    )
    .unwrap();
    assert!(chat.orchestra_roles_json().unwrap().contains("q-reason"));

    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    let store_dir = tempfile::tempdir().unwrap();
    let store_file = benchmark_path(store_dir.path());
    std::fs::write(&store_file, BENCHMARK_V2_JSON).unwrap();
    let store = crate::chatwidget::orchestra_panel::load_benchmark_store(&store_file).unwrap();
    chat.bottom_pane
        .show_selection_view(crate::chatwidget::orchestra_panel::sets_picker(
            draft,
            Ok(store),
        ));

    // Choose Manuel (4th item), verify overlay is still present before Save.
    let select_manual = press_char(&mut chat, &mut events, '4');
    assert!(
        matches!(select_manual, E::SelectManual(_)),
        "{select_manual:?}"
    );
    chat.handle_orchestra_panel_event(select_manual);
    assert!(overlay_path.exists());
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("manual-test"), "{popup}");
    assert!(popup.contains("manual-research"), "{popup}");

    // Save restores manual profile and deletes the overlay.
    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);
    assert!(!overlay_path.exists());
    let effective = chat.orchestra_roles_json().unwrap();
    assert!(effective.contains("manual-test"), "{effective}");
    assert!(effective.contains("manual-research"), "{effective}");
    assert!(!effective.contains("q-reason"), "{effective}");
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn corrupt_overlay_falls_back_to_manual_profile_with_notice() {
    let (mut chat, _events, _operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();
    std::fs::write(&overlay_path, "{broken-json").unwrap();

    let effective = chat.orchestra_roles_json().unwrap();
    assert!(effective.contains("manual-test"), "{effective}");
    assert!(effective.contains("manual-research"), "{effective}");

    chat.open_orchestra_panel(None);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Aktif set okunamadı"), "{popup}");
    assert!(popup.contains("manual-test"), "{popup}");
    assert!(overlay_path.exists());
}

#[tokio::test]
async fn corrupt_or_empty_benchmark_store_shows_error_and_keeps_manual_usable() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let dir = tempfile::tempdir().unwrap();
    let store_file = benchmark_path(dir.path());

    std::fs::write(&store_file, "{bad").unwrap();
    let err = crate::chatwidget::orchestra_panel::load_benchmark_store(&store_file).unwrap_err();
    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    chat.bottom_pane
        .show_selection_view(crate::chatwidget::orchestra_panel::sets_picker(
            draft,
            Err(err),
        ));
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Setler okunamadı"), "{popup}");
    assert!(
        popup.contains("./benchmark/orchestra-benchmark check-catalog"),
        "{popup}"
    );
    assert!(popup.contains("Manuel"), "{popup}");
    let select_manual = press_char(&mut chat, &mut events, '1');
    assert!(
        matches!(select_manual, E::SelectManual(_)),
        "{select_manual:?}"
    );

    std::fs::write(
        &store_file,
        r#"{"schema_version":"2.0","run_id":"empty","created_at":"2026-12-21T10:00:00Z","profiles":{"quality":{},"token_savings":{},"economic":{}}}"#,
    )
    .unwrap();
    let empty_err =
        crate::chatwidget::orchestra_panel::load_benchmark_store(&store_file).unwrap_err();
    assert!(empty_err.contains("boş"), "{empty_err}");
}

#[tokio::test]
async fn esc_keeps_files_and_pause_state_unchanged_and_model_pause_works_with_active_set() {
    let (mut chat, mut events, mut operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    let initial_overlay = r#"{"version":1,"set":"quality","run_id":"run-1","created_at":"2026-12-21T10:00:00Z","roles":{"reasoning":{"provider":"codex","model":"q-reason"}}}"#;
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();
    std::fs::write(&overlay_path, initial_overlay).unwrap();

    chat.pause_orchestra_for_model_selection();
    assert!(chat.is_orchestra_paused());
    assert_eq!(chat.orchestra_roles_json(), None);

    chat.open_orchestra_panel(Some("İsteği koru".into()));
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    chat.handle_orchestra_panel_event(E::SelectManual(draft));
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("İsteği koru"), "{popup}");
    assert!(popup.contains("duraklatıldı"), "{popup}");

    chat.handle_key_event(KeyEvent::from(KeyCode::Esc));
    for event in orchestra_events(&mut events) {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(chat.is_orchestra_paused());
    assert_eq!(
        std::fs::read_to_string(&overlay_path).unwrap(),
        initial_overlay
    );
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
    assert_eq!(chat.bottom_pane.composer_text(), "İsteği koru");

    // Re-open and save the active set snapshot to resume Orchestra.
    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    for event in orchestra_events(&mut events) {
        chat.handle_orchestra_panel_event(event);
    }
    assert!(!chat.is_orchestra_paused());
    assert!(chat.orchestra_roles_json().unwrap().contains("q-reason"));
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
    assert!(submitted_texts(&mut operations).is_empty());
}

#[tokio::test]
async fn failed_manual_save_restores_previous_manual_file_and_keeps_pause() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    let pause_path = chat.config.codex_home.join("orchestra-paused");
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();
    std::fs::write(&pause_path, b"custom-pause\n").unwrap();
    assert!(chat.is_orchestra_paused());

    // A directory at the overlay path makes remove_file fail when saving Manual.
    std::fs::create_dir(&overlay_path).unwrap();

    chat.open_orchestra_panel(None);
    let E::Providers(draft, role) = press_char(&mut chat, &mut events, '2') else {
        panic!("expected reasoning role");
    };
    let models: Vec<CatalogModel> =
        serde_json::from_str(r#"[{"model":"new-reason","efforts":["high"]}]"#).unwrap();
    chat.handle_orchestra_panel_event(E::Models(draft, role, Provider::Codex, models.into()));
    for key in ['1', '2'] {
        let next = press_char(&mut chat, &mut events, key);
        chat.handle_orchestra_panel_event(next);
    }
    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);

    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Kaydedilemedi"), "{popup}");
    assert!(chat.is_orchestra_paused());
    assert_eq!(std::fs::read(&pause_path).unwrap(), b"custom-pause\n");
    assert!(overlay_path.is_dir());
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
}

#[tokio::test]
async fn failed_set_save_preserves_manual_profile_and_pause_state() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    let pause_path = chat.config.codex_home.join("orchestra-paused");
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();
    std::fs::write(&pause_path, b"custom-pause\n").unwrap();
    assert!(chat.is_orchestra_paused());

    // A directory at the overlay path makes atomic snapshot persist fail.
    std::fs::create_dir(&overlay_path).unwrap();

    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    let store_dir = tempfile::tempdir().unwrap();
    let store_file = benchmark_path(store_dir.path());
    std::fs::write(&store_file, BENCHMARK_V2_JSON).unwrap();
    let store = crate::chatwidget::orchestra_panel::load_benchmark_store(&store_file).unwrap();
    chat.bottom_pane
        .show_selection_view(crate::chatwidget::orchestra_panel::sets_picker(
            draft,
            Ok(store),
        ));
    let select = press_char(&mut chat, &mut events, '1');
    chat.handle_orchestra_panel_event(select);

    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Kaydedilemedi"), "{popup}");
    assert!(chat.is_orchestra_paused());
    assert_eq!(std::fs::read(&pause_path).unwrap(), b"custom-pause\n");
    assert!(overlay_path.is_dir());
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
}

#[tokio::test]
async fn corrupt_pause_marker_blocks_manual_and_overlay_save_without_writing_profiles() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    let pause_path = chat.config.codex_home.join("orchestra-paused");
    let initial_overlay = r#"{"version":1,"set":"quality","run_id":"run-1","created_at":"2026-12-21T10:00:00Z","roles":{"reasoning":{"provider":"codex","model":"q-reason"}}}"#;
    std::fs::write(&manual_path, MANUAL_PROFILE_JSON).unwrap();
    std::fs::create_dir(&pause_path).unwrap();

    // Manual save must fail before touching the manual file.
    chat.open_orchestra_panel(None);
    let E::Providers(draft, role) = press_char(&mut chat, &mut events, '2') else {
        panic!("expected reasoning role");
    };
    let models: Vec<CatalogModel> =
        serde_json::from_str(r#"[{"model":"new-reason","efforts":["high"]}]"#).unwrap();
    chat.handle_orchestra_panel_event(E::Models(draft, role, Provider::Codex, models.into()));
    for key in ['1', '2'] {
        let next = press_char(&mut chat, &mut events, key);
        chat.handle_orchestra_panel_event(next);
    }
    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Kaydedilemedi"), "{popup}");
    assert!(pause_path.is_dir());
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
    assert!(!overlay_path.exists());

    // Overlay save must fail before touching either the overlay or manual file.
    std::fs::write(&overlay_path, initial_overlay).unwrap();
    chat.open_orchestra_panel(None);
    let E::Providers(draft, role) = press_char(&mut chat, &mut events, '5') else {
        panic!("expected testing role");
    };
    let models: Vec<CatalogModel> =
        serde_json::from_str(r#"[{"model":"edited-test","efforts":["low"]}]"#).unwrap();
    chat.handle_orchestra_panel_event(E::Models(draft, role, Provider::Codex, models.into()));
    for key in ['1', '2'] {
        let next = press_char(&mut chat, &mut events, key);
        chat.handle_orchestra_panel_event(next);
    }
    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Kaydedilemedi"), "{popup}");
    assert!(pause_path.is_dir());
    assert_eq!(
        std::fs::read_to_string(&overlay_path).unwrap(),
        initial_overlay
    );
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        MANUAL_PROFILE_JSON
    );
}

#[tokio::test]
async fn corrupt_manual_blocks_open_save_and_preserves_healthy_active_set_on_select_manual() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    let pause_path = chat.config.codex_home.join("orchestra-paused");
    let corrupt_manual = "{broken-manual";
    let initial_overlay = r#"{"version":1,"set":"quality","run_id":"run-1","created_at":"2026-12-21T10:00:00Z","roles":{"reasoning":{"provider":"codex","model":"q-reason"}}}"#;
    std::fs::write(&manual_path, corrupt_manual).unwrap();
    std::fs::write(&overlay_path, initial_overlay).unwrap();

    // Opening with a healthy active set keeps it active even when manual is corrupt.
    chat.open_orchestra_panel(None);
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("q-reason"), "{popup}");
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(set_draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    chat.handle_orchestra_panel_event(E::SelectManual(set_draft));
    let popup = render_bottom_popup(&chat, 100);
    assert!(
        popup.contains("Manuel atamalar okunamadı; mevcut görünüm korundu"),
        "{popup}"
    );
    assert!(popup.contains("q-reason"), "{popup}");

    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        corrupt_manual
    );
    assert!(overlay_path.exists());
    assert!(chat.orchestra_roles_json().unwrap().contains("q-reason"));

    // Without an active set, corrupt manual blocks Kaydet in both UI and direct Save events.
    std::fs::remove_file(&overlay_path).unwrap();
    std::fs::write(&pause_path, b"custom-pause\n").unwrap();
    chat.open_orchestra_panel(None);
    let popup = render_bottom_popup(&chat, 100);
    assert!(
        popup.contains("Manuel atamalar okunamadı; Kaydet engellendi"),
        "{popup}"
    );
    let normalized_popup = popup.split_whitespace().collect::<Vec<_>>().join(" ");
    assert!(
        normalized_popup.contains("Kaydet (disabled)")
            && normalized_popup.contains("Manuel profil bozuk; üzerine yazılmadı"),
        "{popup}"
    );
    // Disabled Kaydet is skipped by Down navigation, so SAVE_DOWNS lands on Kayıtlı model setleri.
    press_down(&mut chat, SAVE_DOWNS);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(manual_draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    chat.handle_orchestra_panel_event(E::Save(manual_draft));
    let popup = render_bottom_popup(&chat, 100);
    assert!(popup.contains("Kaydedilemedi"), "{popup}");
    assert_eq!(
        std::fs::read_to_string(&manual_path).unwrap(),
        corrupt_manual
    );
    assert_eq!(std::fs::read(&pause_path).unwrap(), b"custom-pause\n");
}

#[tokio::test]
async fn missing_manual_is_valid_empty_profile_on_select_manual() {
    let (mut chat, mut events, _operations) = chat_with_thread().await;
    let manual_path = chat.config.codex_home.join("orchestra-role-models.json");
    let overlay_path = chat.config.codex_home.join(ACTIVE_SET_FILE);
    assert!(!manual_path.exists());
    std::fs::write(
        &overlay_path,
        r#"{"version":1,"set":"quality","run_id":"run-1","created_at":"2026-12-21T10:00:00Z","roles":{"reasoning":{"provider":"codex","model":"q-reason"}}}"#,
    )
    .unwrap();

    chat.open_orchestra_panel(None);
    press_down(&mut chat, SAVE_DOWNS + 1);
    chat.handle_key_event(KeyEvent::from(KeyCode::Enter));
    let E::Sets(draft) = orchestra_events(&mut events).pop().expect("sets event") else {
        panic!("expected sets event");
    };
    chat.handle_orchestra_panel_event(E::SelectManual(draft));
    let popup = render_bottom_popup(&chat, 100);
    assert!(!popup.contains("okunamadı"), "{popup}");
    assert!(!popup.contains("engellendi"), "{popup}");

    let save = press_save(&mut chat, &mut events);
    chat.handle_orchestra_panel_event(save);
    assert!(!overlay_path.exists());
    assert_eq!(std::fs::read_to_string(&manual_path).unwrap(), "{}");
    assert_eq!(chat.orchestra_roles_json(), None);
}
