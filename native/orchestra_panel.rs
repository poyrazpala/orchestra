//! Orchestra panel opened by `/orchestra`.
//!
//! `/orchestra` opens the role-model screen. **Kaydet** persists each role’s provider, model,
//! and effort. The panel uses the same navigation as the other Codex pickers.

use super::*;
use crate::bottom_pane::popup_consts::standard_popup_hint_line;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::sync::{Arc, LazyLock, Mutex, Weak};

#[path = "orchestra_panel_chief.rs"]
mod orchestra_panel_chief;
#[path = "orchestra_panel_guides.rs"]
mod orchestra_panel_guides;
#[path = "orchestra_panel_sets.rs"]
mod orchestra_panel_sets;
pub(crate) use orchestra_panel_chief::start_with_chief;
#[cfg(test)]
pub(crate) use orchestra_panel_chief::started_with;
pub(crate) use orchestra_panel_sets::BenchmarkSetKind;
#[cfg(test)]
pub(crate) use orchestra_panel_sets::{ACTIVE_SET_FILE, load_benchmark_store, sets_picker};
use orchestra_panel_sets::{ActiveSetSnapshot, DraftSource};

pub(crate) const ORCHESTRA_PANEL_VIEW_ID: &str = "orchestra-panel";
const ORCHESTRA_PANEL_SUBTITLE: &str =
    "Chief seninle konuşur ve işi yönetir, diğer roller onun alt ajanlarıdır.";

/// Outcome of the Orchestra panel, routed back to the chat widget through the app event loop.
#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum OrchestraPanelEvent {
    Cancel {
        request: Option<String>,
    },
    Roles(RoleDraft),
    Providers(RoleDraft, Role),
    Load(RoleDraft, Role, Provider),
    Loaded(
        RoleDraft,
        Role,
        Provider,
        LoadingView,
        Result<Vec<CatalogModel>, String>,
    ),
    Models(RoleDraft, Role, Provider, Arc<[CatalogModel]>),
    Efforts(RoleDraft, Role, Provider, Arc<[CatalogModel]>, usize),
    Sets(RoleDraft),
    SelectSet {
        draft: RoleDraft,
        kind: BenchmarkSetKind,
        run_id: String,
        created_at: String,
        roles: Assignments,
    },
    SelectManual(RoleDraft),
    Save(RoleDraft),
    /// The output of one of `REPORTS`.
    Report(Result<String, String>),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Role {
    // Files saved before the role was renamed use `chef`.
    #[serde(alias = "chef")]
    Chief,
    Reasoning,
    Execution,
    Debugging,
    Testing,
    Research,
    #[serde(rename = "image_generation")]
    ImageGeneration,
    #[serde(rename = "computer_use")]
    ComputerUse,
    #[serde(rename = "sound_engineer")]
    SoundEngineer,
    #[serde(rename = "video_engineer")]
    VideoEngineer,
}

impl Role {
    fn label(self) -> &'static str {
        match self {
            Self::Chief => "Chief",
            Self::ComputerUse => "Computer Use",
            Self::Reasoning => "Reasoning",
            Self::Execution => "Execution",
            Self::Debugging => "Debugging",
            Self::Testing => "Testing",
            Self::Research => "Research",
            Self::ImageGeneration => "Image Generation",
            Self::SoundEngineer => "Sound Engineer",
            Self::VideoEngineer => "Video Engineer",
        }
    }

    /// Does the role listen to or watch files? Only Gemini models on Antigravity can.
    fn needs_media(self) -> bool {
        matches!(self, Self::SoundEngineer | Self::VideoEngineer)
    }

    /// Why this role cannot use a model of a tool that it may use. `orchestra` has the same rule.
    fn refuses_model(self, model: &str) -> Option<&'static str> {
        (self.needs_media() && !model.to_lowercase().starts_with("gemini"))
            .then_some("Ses ve videoyu yalnız Gemini modelleri açabiliyor.")
    }

    /// The name in the saved files and in commands.
    fn key(self) -> String {
        self.label().to_lowercase().replace(' ', "_")
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Provider {
    Codex,
    Antigravity,
    OpenCode,
    Claude,
}

impl Provider {
    fn slug(self) -> &'static str {
        match self {
            Self::Codex => "codex",
            Self::Antigravity => "antigravity",
            Self::OpenCode => "opencode",
            Self::Claude => "claude",
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::Codex => "Codex CLI",
            Self::Antigravity => "Antigravity CLI",
            Self::OpenCode => "OpenCode CLI",
            Self::Claude => "Claude Code",
        }
    }

    /// Why a role cannot use this tool. `orchestra` has the same rules.
    fn refuses(self, role: Role) -> Option<&'static str> {
        match self {
            Self::OpenCode if role != Role::Execution => {
                Some("OpenCode CLI yalnızca Execution rolü için kullanılır.")
            }
            Self::Codex | Self::Claude if role.needs_media() => {
                Some("Ses ve videoyu yalnız Antigravity'deki Gemini modelleri açabiliyor.")
            }
            Self::Claude if matches!(role, Role::ImageGeneration | Role::ComputerUse) => {
                Some("Claude Code bu rolün aracını sunmaz.")
            }
            _ => None,
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct Assignment {
    provider: Provider,
    model: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    effort: Option<String>,
}

pub(crate) type Assignments = BTreeMap<Role, Assignment>;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct RoleDraft {
    request: Option<String>,
    roles: Assignments,
    source: DraftSource,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub(crate) struct CatalogModel {
    model: String,
    efforts: Vec<String>,
    /// Which version a Claude alias stands for, such as "Opus 5.6".
    #[serde(default)]
    name: Option<String>,
}

// Only the loading popup retains a strong reference. A late result cannot replace a
// newer popup, even if the user opened the same provider and role again.
#[derive(Clone, Debug)]
pub(crate) struct LoadingView(Weak<()>);
impl PartialEq for LoadingView {
    fn eq(&self, other: &Self) -> bool {
        self.0.ptr_eq(&other.0)
    }
}
impl Eq for LoadingView {}

const LOADING_VIEW_ID: &str = "orchestra-loading";
const PROFILE: &str = "orchestra-role-models.json";
const PAUSED_MARKER: &str = "orchestra-paused";
/// Commands of `orchestra` that show their output in the chat: `/orchestra usage`.
const REPORTS: [&str; 2] = ["usage", "doctor"];

const PROGRAM: &str = if cfg!(windows) {
    "orchestra.cmd"
} else {
    "orchestra"
};

/// The folder of the Orchestra installation that this program belongs to.
fn installation() -> Result<std::path::PathBuf, String> {
    let exe = std::env::current_exe()
        .and_then(dunce::canonicalize)
        .map_err(|e| e.to_string())?;
    exe.ancestors()
        .nth(3)
        .filter(|_| exe.with_extension("").ends_with(".orchestra/native/codex"))
        .map(std::path::Path::to_path_buf)
        .ok_or_else(|| "Orchestra kurulum dizini bulunamadı.".to_string())
}

fn run_orchestra(args: &[&str]) -> Result<std::process::Output, String> {
    let root = installation()?;
    std::process::Command::new(root.join(PROGRAM))
        .args(args)
        .output()
        .map_err(|e| e.to_string())
}

/// `orchestra doctor` ends with an error code when it has found a problem, and the output names it.
fn report(command: &str) -> Result<String, String> {
    let output = run_orchestra(&[command])?;
    let text = String::from_utf8_lossy(&output.stdout).trim().to_string();
    if text.is_empty() {
        return Err(String::from_utf8_lossy(&output.stderr).trim().to_string());
    }
    Ok(text)
}

fn model_catalog(provider: Provider) -> Result<Vec<CatalogModel>, String> {
    let output = run_orchestra(&["models", provider.slug(), "--json"])?;
    if !output.status.success() {
        return Err(String::from_utf8_lossy(&output.stderr).trim().to_string());
    }
    let models: Vec<CatalogModel> =
        serde_json::from_slice(&output.stdout).map_err(|e| e.to_string())?;
    if models.is_empty() {
        return Err("Katalogda model yok.".into());
    }
    Ok(models)
}

fn event_row(
    name: impl Into<String>,
    description: Option<String>,
    event: OrchestraPanelEvent,
) -> SelectionItem {
    SelectionItem {
        name: name.into(),
        description,
        actions: vec![Box::new(move |tx| {
            tx.send(AppEvent::OrchestraPanel(event.clone()))
        })],
        dismiss_on_select: true,
        ..Default::default()
    }
}

fn picker(
    title: String,
    subtitle: String,
    items: Vec<SelectionItem>,
    back: OrchestraPanelEvent,
) -> SelectionViewParams {
    SelectionViewParams {
        title: Some(title),
        subtitle: Some(subtitle),
        items,
        on_cancel: Some(Box::new(move |tx| {
            tx.send(AppEvent::OrchestraPanel(back.clone()))
        })),
        ..SelectionViewParams::picker()
    }
}

fn normalized_request(request: Option<String>) -> Option<String> {
    request
        .map(|request| request.trim().to_string())
        .filter(|request| !request.is_empty())
}

impl ChatWidget {
    fn read_orchestra_roles(&self) -> Result<Assignments, String> {
        orchestra_panel_sets::read_effective_roles(&self.config.codex_home)
    }

    pub(crate) fn is_orchestra_paused(&self) -> bool {
        self.config.codex_home.join(PAUSED_MARKER).is_file()
    }

    fn read_pause_marker(&self) -> std::io::Result<Option<Vec<u8>>> {
        let marker = self.config.codex_home.join(PAUSED_MARKER);
        let metadata = match std::fs::symlink_metadata(&marker) {
            Ok(metadata) => metadata,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(None),
            Err(err) => return Err(err),
        };
        if !metadata.file_type().is_file() {
            return Err(std::io::Error::new(
                std::io::ErrorKind::InvalidData,
                "orchestra-paused normal bir dosya değil",
            ));
        }
        std::fs::read(marker).map(Some)
    }

    fn set_orchestra_paused(&self, paused: bool) -> std::io::Result<()> {
        let marker = self.config.codex_home.join(PAUSED_MARKER);
        if paused {
            orchestra_panel_sets::write_bytes_atomic(&marker, b"model\n")
        } else {
            match std::fs::remove_file(marker) {
                Ok(()) => Ok(()),
                Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(()),
                Err(err) => Err(err),
            }
        }
    }

    fn save_and_unpause_orchestra(&self, draft: &RoleDraft) -> std::io::Result<bool> {
        let previous_pause = self.read_pause_marker()?;
        let was_paused = previous_pause.is_some();
        if was_paused {
            self.set_orchestra_paused(false)?;
        }
        if let Err(err) = self.save_orchestra_draft(draft) {
            if let Some(bytes) = previous_pause {
                let _ = orchestra_panel_sets::write_bytes_atomic(
                    &self.config.codex_home.join(PAUSED_MARKER),
                    &bytes,
                );
            }
            return Err(err);
        }
        Ok(was_paused)
    }

    /// Pause Orchestra when an app event carries the user's choice of a single model.
    pub(crate) fn pause_orchestra_on_model_choice(&mut self, event: &AppEvent, from_picker: bool) {
        let chosen = match event {
            AppEvent::ApplyModelSelection { .. }
            | AppEvent::ApplyAdvancedReasoning { .. }
            | AppEvent::UpdateLunaReserveReasoning { .. } => true,
            AppEvent::UpdateModel(_) => from_picker,
            AppEvent::SelectSessionModel { model, effort, .. } => {
                // `/persistent` and `/goal` keep the model and only switch persistent mode.
                let persistent = Some(ReasoningEffortConfig::Persistent);
                let (current, current_effort) = self.selected_model_and_effort();
                *model != current || (*effort == persistent) == (current_effort == persistent)
            }
            _ => false,
        };
        if chosen {
            self.pause_orchestra_for_model_selection();
        }
    }

    /// Pause Orchestra when the user explicitly selects a single model via `/model`.
    pub(crate) fn pause_orchestra_for_model_selection(&mut self) {
        self.leave_orchestra_chief();
        let has_roles = self
            .read_orchestra_roles()
            .ok()
            .is_some_and(|roles| !roles.is_empty());
        if !has_roles || self.is_orchestra_paused() {
            return;
        }
        if self.set_orchestra_paused(true).is_ok() {
            self.add_info_message(
                "Tek model seçildi; Orchestra duraklatıldı. Sonraki istekler yalnız bu modelle \
                 yapılır. Tekrar açmak için /orchestra yaz."
                    .into(),
                None,
            );
            self.request_redraw();
        }
    }

    #[cfg(test)]
    pub(super) fn orchestra_roles_json(&self) -> Option<String> {
        if self.is_orchestra_paused() {
            return None;
        }
        let roles = self.read_orchestra_roles().ok()?;
        if roles.is_empty() {
            return None;
        }
        serde_json::to_string(&roles).ok()
    }

    pub(super) fn orchestra_prefers_antigravity(&self) -> bool {
        let Some(sample) = self.rate_limit_snapshots_by_limit_id.get("codex") else {
            return false;
        };
        let now = chrono::Local::now();
        let age = now - sample.captured_at;
        (chrono::Duration::zero()..=chrono::Duration::minutes(15)).contains(&age)
            && sample
                .primary
                .iter()
                .chain(sample.secondary.iter())
                .any(|window| {
                    window.window_minutes == Some(300)
                        && window.used_percent > 75.0
                        && window
                            .resets_at_unix
                            .is_none_or(|reset| reset > now.timestamp())
                })
    }

    fn save_orchestra_draft(&self, draft: &RoleDraft) -> std::io::Result<()> {
        let home = self.config.codex_home.as_path();
        match &draft.source {
            DraftSource::Manual => {
                orchestra_panel_sets::save_manual_and_clear_overlay(home, &draft.roles)
            }
            DraftSource::Set {
                kind,
                run_id,
                created_at,
            } => {
                let snapshot = ActiveSetSnapshot::new(
                    *kind,
                    run_id.clone(),
                    created_at.clone(),
                    draft.roles.clone(),
                );
                orchestra_panel_sets::save_active_set(home, &snapshot)
            }
        }
    }

    fn role_picker(&mut self, draft: RoleDraft, notice: Option<String>) {
        use OrchestraPanelEvent as E;
        let mut items = Vec::new();
        for role in [
            Role::Chief,
            Role::Reasoning,
            Role::Execution,
            Role::Debugging,
            Role::Testing,
            Role::Research,
            Role::ImageGeneration,
            Role::ComputerUse,
            Role::SoundEngineer,
            Role::VideoEngineer,
        ] {
            let description = draft
                .roles
                .get(&role)
                .map(|a| match a.effort.as_deref() {
                    Some(effort) => format!("{} · {} · {effort}", a.provider.label(), a.model),
                    None if a.provider == Provider::OpenCode => {
                        format!("{} · {}", a.provider.label(), a.model)
                    }
                    None => format!("{} · {} · varsayılan", a.provider.label(), a.model),
                })
                .unwrap_or_else(|| "Atanmadı".into());
            items.push(event_row(
                role.label(),
                Some(description),
                E::Providers(draft.clone(), role),
            ));
        }
        let manual_error = matches!(draft.source, DraftSource::Manual)
            .then(|| orchestra_panel_sets::read_manual_roles(&self.config.codex_home).err())
            .flatten();
        let paused = self.is_orchestra_paused() && !draft.roles.is_empty();
        let save_description = orchestra_panel_sets::save_description(&draft.source, paused);
        let mut save_item = event_row("Kaydet", Some(save_description), E::Save(draft.clone()));
        if let Some(err) = &manual_error {
            save_item.disabled_reason =
                Some(format!("Manuel profil bozuk; üzerine yazılmadı: {err}"));
        }
        items.push(save_item);
        items.push(event_row(
            "Kayıtlı model setleri",
            Some(orchestra_panel_sets::sets_row_description(&draft.source)),
            E::Sets(draft.clone()),
        ));
        let subtitle = notice.unwrap_or_else(|| {
            if let Some(err) = manual_error {
                format!("Manuel atamalar okunamadı; Kaydet engellendi: {err}")
            } else {
                orchestra_panel_sets::role_picker_subtitle(
                    &draft.source,
                    draft.request.as_deref(),
                    paused,
                )
            }
        });
        let back = E::Cancel {
            request: draft.request,
        };
        let mut params = picker("Orchestra · Rol modelleri".into(), subtitle, items, back);
        params.view_id = Some(ORCHESTRA_PANEL_VIEW_ID);
        params.max_visible_rows = params.items.len();
        params.footer_hint = Some(standard_popup_hint_line());
        self.bottom_pane.show_selection_view(params);
    }

    fn catalog_picker(
        draft: RoleDraft,
        role: Role,
        provider: Provider,
        models: Arc<[CatalogModel]>,
    ) -> SelectionViewParams {
        use OrchestraPanelEvent as E;
        let items = models
            .iter()
            .enumerate()
            .map(|(idx, model)| {
                let event = if provider == Provider::OpenCode {
                    let mut next = draft.clone();
                    next.roles.insert(
                        role,
                        Assignment {
                            provider,
                            model: model.model.clone(),
                            effort: None,
                        },
                    );
                    E::Roles(next)
                } else {
                    E::Efforts(draft.clone(), role, provider, models.clone(), idx)
                };
                let mut item = event_row(&model.model, model.name.clone(), event);
                item.disabled_reason = role.refuses_model(&model.model).map(Into::into);
                item
            })
            .collect();
        picker(
            format!("{} · {}", role.label(), provider.label()),
            "Model seç.".into(),
            items,
            E::Providers(draft, role),
        )
    }

    /// Open the Orchestra panel, carrying any inline `/orchestra <istek>` text into the screen.
    /// The name of a report alone shows that report instead.
    pub(crate) fn open_orchestra_panel(&mut self, request: Option<String>) {
        let request = normalized_request(request);
        if let Some(command) = REPORTS
            .into_iter()
            .find(|name| request.as_deref() == Some(*name))
        {
            self.add_info_message(
                format!("orchestra {command} çalışıyor…"),
                /*hint*/ None,
            );
            let tx = self.app_event_tx.clone();
            tokio::task::spawn_blocking(move || {
                tx.send(AppEvent::OrchestraPanel(OrchestraPanelEvent::Report(
                    report(command),
                )));
            });
            return;
        }
        let (draft, notice) =
            orchestra_panel_sets::load_effective_draft(&self.config.codex_home, request);
        self.role_picker(draft, notice);
        self.request_redraw();
    }

    /// Apply assignment changes and restore any inline prompt to the composer.
    pub(crate) fn handle_orchestra_panel_event(&mut self, event: OrchestraPanelEvent) {
        match event {
            OrchestraPanelEvent::Roles(draft) => self.role_picker(draft, None),
            OrchestraPanelEvent::Providers(draft, role) => {
                use OrchestraPanelEvent as E;
                let mut items = Vec::new();
                for provider in [
                    Provider::Codex,
                    Provider::Antigravity,
                    Provider::OpenCode,
                    Provider::Claude,
                ] {
                    let mut item = event_row(
                        provider.label(),
                        None,
                        E::Load(draft.clone(), role, provider),
                    );
                    item.disabled_reason = provider.refuses(role).map(Into::into);
                    items.push(item);
                }
                if draft.roles.contains_key(&role) {
                    let mut cleared = draft.clone();
                    cleared.roles.remove(&role);
                    items.push(event_row("Atamayı kaldır", None, E::Roles(cleared)));
                }
                self.bottom_pane.show_selection_view(picker(
                    role.label().to_string(),
                    orchestra_panel_guides::provider_picker_subtitle(role),
                    items,
                    E::Roles(draft),
                ));
            }
            OrchestraPanelEvent::Load(draft, role, provider) => {
                use OrchestraPanelEvent as E;
                let lifetime = Arc::new(());
                let view = LoadingView(Arc::downgrade(&lifetime));
                let back = E::Providers(draft.clone(), role);
                let mut params = picker(
                    format!("{} · {}", role.label(), provider.label()),
                    "Modeller yükleniyor…".into(),
                    vec![],
                    back.clone(),
                );
                params.view_id = Some(LOADING_VIEW_ID);
                params.on_cancel = Some(Box::new(move |tx| {
                    let _guard = &lifetime;
                    tx.send(AppEvent::OrchestraPanel(back.clone()));
                }));
                self.bottom_pane.show_selection_view(params);
                let tx = self.app_event_tx.clone();
                tokio::task::spawn_blocking(move || {
                    let models = model_catalog(provider);
                    tx.send(AppEvent::OrchestraPanel(E::Loaded(
                        draft, role, provider, view, models,
                    )));
                });
            }
            OrchestraPanelEvent::Loaded(draft, role, provider, view, result) => {
                if view.0.upgrade().is_none() {
                    return;
                }
                use OrchestraPanelEvent as E;
                let params = match result {
                    Ok(models) => Self::catalog_picker(draft, role, provider, models.into()),
                    Err(error) => picker(
                        format!("{} kataloğu açılamadı", provider.label()),
                        error,
                        vec![event_row(
                            "Tekrar dene",
                            None,
                            E::Load(draft.clone(), role, provider),
                        )],
                        E::Providers(draft, role),
                    ),
                };
                self.bottom_pane
                    .replace_selection_view_if_present(LOADING_VIEW_ID, params);
            }
            OrchestraPanelEvent::Models(draft, role, provider, models) => {
                self.bottom_pane
                    .show_selection_view(Self::catalog_picker(draft, role, provider, models));
            }
            OrchestraPanelEvent::Efforts(draft, role, provider, models, index) => {
                use OrchestraPanelEvent as E;
                let model = &models[index];
                let items = std::iter::once(None)
                    .chain(model.efforts.iter().map(Some))
                    .map(|effort| {
                        let mut next = draft.clone();
                        next.roles.insert(
                            role,
                            Assignment {
                                provider,
                                model: model.model.clone(),
                                effort: effort.cloned(),
                            },
                        );
                        event_row(
                            effort.map(String::as_str).unwrap_or("Varsayılan"),
                            None,
                            E::Roles(next),
                        )
                    })
                    .collect();
                self.bottom_pane.show_selection_view(picker(
                    format!(
                        "{} · {}",
                        role.label(),
                        model.name.as_ref().unwrap_or(&model.model)
                    ),
                    "Efor seç.".into(),
                    items,
                    E::Models(draft, role, provider, models),
                ));
            }
            OrchestraPanelEvent::Sets(draft) => {
                let store = orchestra_panel_sets::load_benchmark_store_from_env();
                self.bottom_pane
                    .show_selection_view(orchestra_panel_sets::sets_picker(draft, store));
            }
            OrchestraPanelEvent::SelectSet {
                mut draft,
                kind,
                run_id,
                created_at,
                roles,
            } => {
                if roles.is_empty() {
                    self.bottom_pane
                        .show_selection_view(orchestra_panel_sets::sets_picker(
                            draft,
                            Err("Seçilen sette rol ataması yok.".into()),
                        ));
                } else if let Err(err) = orchestra_panel_sets::validate_assignments(&roles) {
                    self.bottom_pane
                        .show_selection_view(orchestra_panel_sets::sets_picker(draft, Err(err)));
                } else {
                    let (merged, notice) = match orchestra_panel_sets::read_manual_roles(
                        &self.config.codex_home,
                    ) {
                        Ok(manual) => (
                            orchestra_panel_sets::merge_with_manual(&manual, &roles),
                            None,
                        ),
                        Err(err) => (
                            roles,
                            Some(format!(
                                "Manuel profil okunamadığı için yalnız set rolleri yüklendi: {err}"
                            )),
                        ),
                    };
                    draft.roles = merged;
                    draft.source = DraftSource::Set {
                        kind,
                        run_id,
                        created_at,
                    };
                    self.role_picker(draft, notice);
                }
            }
            OrchestraPanelEvent::SelectManual(mut draft) => {
                match orchestra_panel_sets::read_manual_roles(&self.config.codex_home) {
                    Ok(roles) => {
                        draft.roles = roles;
                        draft.source = DraftSource::Manual;
                        self.role_picker(draft, None);
                    }
                    Err(err) => {
                        self.role_picker(
                            draft,
                            Some(format!(
                                "Manuel atamalar okunamadı; mevcut görünüm korundu: {err}"
                            )),
                        );
                    }
                }
            }
            OrchestraPanelEvent::Save(draft) => match self.save_and_unpause_orchestra(&draft) {
                Err(e) => {
                    self.role_picker(draft, Some(format!("Kaydedilemedi: {e}")));
                }
                Ok(was_paused) => {
                    let message = if draft.roles.is_empty() {
                        "Orchestra rol atamaları kapalı.".to_string()
                    } else if was_paused {
                        "Orchestra yeniden etkinleştirildi.".to_string()
                    } else {
                        match &draft.source {
                            DraftSource::Manual => {
                                "Orchestra rol modelleri kaydedildi.".to_string()
                            }
                            DraftSource::Set { kind, .. } => {
                                format!("Orchestra {} seti kaydedildi.", kind.label())
                            }
                        }
                    };
                    let lead = self.follow_saved_orchestra_roles(&draft.roles);
                    self.add_info_message(message, lead);
                    self.handle_orchestra_panel_event(OrchestraPanelEvent::Cancel {
                        request: draft.request,
                    });
                }
            },
            OrchestraPanelEvent::Report(Ok(text)) => self.add_plain_history_lines(
                text.lines()
                    .map(|line| Line::from(line.to_string()))
                    .collect(),
            ),
            OrchestraPanelEvent::Report(Err(error)) => self.add_error_message(error),
            OrchestraPanelEvent::Cancel { request } => {
                if let Some(request) = normalized_request(request)
                    && self.bottom_pane.composer_text().is_empty()
                {
                    self.bottom_pane
                        .set_composer_text(request, Vec::new(), Vec::new());
                }
            }
        }
        self.request_redraw();
    }
}
