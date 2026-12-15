//! Orkestra panel opened by `/orchestra`.
//!
//! `/orchestra` opens the role-model screen. **Kaydet** persists each role’s provider, model,
//! and effort. The panel uses the same navigation as the other Codex pickers.

use super::*;
use crate::bottom_pane::popup_consts::standard_popup_hint_line;
use serde::{Deserialize, Serialize};
use std::collections::BTreeMap;
use std::sync::{Arc, Weak};

pub(crate) const ORCHESTRA_PANEL_VIEW_ID: &str = "orchestra-panel";
pub(crate) const ORCHESTRA_PANEL_TITLE: &str = "Orkestra";
const ORCHESTRA_PANEL_SUBTITLE: &str =
    "Rollere model ve efor ata; Kaydet ile sonraki isteklerde yönlendirme olarak kullan.";

/// Outcome of the Orkestra panel, routed back to the chat widget through the app event loop.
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
    Save(RoleDraft),
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, PartialOrd, Ord, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Role {
    Chef,
    Reasoning,
    Execution,
    Debugging,
    Testing,
    Research,
    #[serde(rename = "image_generation")]
    ImageGeneration,
    #[serde(rename = "computer_use")]
    ComputerUse,
}

impl Role {
    fn label(self) -> &'static str {
        match self {
            Self::Chef => "Chef",
            Self::ComputerUse => "Computer Use",
            Self::Reasoning => "Reasoning",
            Self::Execution => "Execution",
            Self::Debugging => "Debugging",
            Self::Testing => "Testing",
            Self::Research => "Research",
            Self::ImageGeneration => "Image Generation",
        }
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "lowercase")]
pub(crate) enum Provider {
    Codex,
    Antigravity,
    OpenCode,
}

impl Provider {
    fn slug(self) -> &'static str {
        match self {
            Self::Codex => "codex",
            Self::Antigravity => "antigravity",
            Self::OpenCode => "opencode",
        }
    }

    fn label(self) -> &'static str {
        match self {
            Self::Codex => "Codex CLI",
            Self::Antigravity => "Antigravity CLI",
            Self::OpenCode => "OpenCode CLI",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
struct Assignment {
    provider: Provider,
    model: String,
    #[serde(skip_serializing_if = "Option::is_none")]
    effort: Option<String>,
}

type Assignments = BTreeMap<Role, Assignment>;

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct RoleDraft {
    request: Option<String>,
    roles: Assignments,
}

#[derive(Clone, Debug, PartialEq, Eq, Deserialize)]
pub(crate) struct CatalogModel {
    model: String,
    efforts: Vec<String>,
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

fn model_catalog(provider: Provider) -> Result<Vec<CatalogModel>, String> {
    let exe = std::env::current_exe()
        .and_then(std::fs::canonicalize)
        .map_err(|e| e.to_string())?;
    let root = exe
        .ancestors()
        .nth(3)
        .filter(|_| exe.ends_with(".orkestra/native/codex"))
        .ok_or_else(|| "Orkestra kurulum dizini bulunamadı.".to_string())?;
    let output = std::process::Command::new(root.join("orkestra"))
        .args(["models", provider.slug(), "--json"])
        .output()
        .map_err(|e| e.to_string())?;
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
        let bytes = match std::fs::read(self.config.codex_home.join(PROFILE)) {
            Ok(bytes) => bytes,
            Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(Assignments::new()),
            Err(err) => return Err(err.to_string()),
        };
        let roles: Assignments = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
        if roles.iter().any(|(role, a)| {
            a.model.trim().is_empty()
                || a.model.chars().any(char::is_control)
                || a.effort
                    .as_ref()
                    .is_some_and(|e| e.trim().is_empty() || e.chars().any(char::is_control))
                || (matches!(role, Role::Chef | Role::ComputerUse) && a.provider != Provider::Codex)
                || (a.provider == Provider::OpenCode
                    && (*role != Role::Execution || a.effort.is_some()))
        }) {
            return Err("Rol ataması geçersiz.".into());
        }
        Ok(roles)
    }

    pub(crate) fn is_orchestra_paused(&self) -> bool {
        self.config.codex_home.join(PAUSED_MARKER).is_file()
    }

    fn set_orchestra_paused(&self, paused: bool) -> std::io::Result<()> {
        let marker = self.config.codex_home.join(PAUSED_MARKER);
        if paused {
            std::fs::write(marker, b"model\n")
        } else {
            match std::fs::remove_file(marker) {
                Ok(()) => Ok(()),
                Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(()),
                Err(err) => Err(err),
            }
        }
    }

    /// Pause Orchestra when the user explicitly selects a single model via `/model`.
    pub(crate) fn pause_orchestra_for_model_selection(&mut self) {
        let has_roles = self
            .read_orchestra_roles()
            .ok()
            .is_some_and(|roles| !roles.is_empty());
        if !has_roles || self.is_orchestra_paused() {
            return;
        }
        if self.set_orchestra_paused(true).is_ok() {
            self.add_info_message(
                "Tek model seçildi; Orkestra duraklatıldı. Tekrar açmak için /orchestra yaz."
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

    pub(super) fn append_orchestra_profile(&self, text: &str, items: &mut Vec<UserInput>) {
        let text = text.trim_start();
        if text.is_empty()
            || text.starts_with(['!', '/'])
            || text.split_whitespace().any(|word| word == "$orchestra")
            || items
                .iter()
                .any(|item| matches!(item, UserInput::Skill { name, .. } if name == "orchestra"))
        {
            return;
        }
        if self.is_orchestra_paused() {
            return;
        }
        let Ok(assignments) = self.read_orchestra_roles() else {
            return;
        };
        if assignments.is_empty() {
            return;
        }
        let chef = if assignments.contains_key(&Role::Chef) {
            "\nChef tüm ajanların üstündeki kıdemli mühendistir. İş devretmeden önce atanan Chef'e hedefi, kapsamı ve rolleri ilet. Görev dağılımını, bağımlılıkları ve kabul ölçütlerini Chef belirlesin. Her ajanın çıktısını ve kanıtlarını bağımlı işe veya teslime geçmeden Chef'e denetlet. Eksikleri ilgili ajana yönlendir ve yeniden denetlet. Chef erişilemezse veya onay vermezse engeli bildir. Kullanıcı talimatlarını ve izinleri koru."
        } else {
            ""
        };
        let Ok(roles) = serde_json::to_string(&assignments) else {
            return;
        };
        let quota_guidance = if self.orchestra_prefers_antigravity() {
            "\nCodex’in 5 saatlik kotası düşük. Ataması olmayan ve yerel araç veya çalışma dizini \
             gerektirmeyen inceleme görevlerinde uygun bir Antigravity modeli tercih et."
        } else {
            ""
        };
        items.push(UserInput::Text {
            text: format!(
                "Orkestra rol atamaları (yalnızca yönlendirme): {roles}\n\
                 Alt görevleri devrederken ilgili sağlayıcı, model ve eforu kullan. Bu seçimler \
                 kendi başına Orkestra planı veya iş akışı başlatmaz. Research için kaynak erişimi, \
                 Image Generation için görsel üretme aracı gerekir. Computer Use için gerçek arayüz aracı gerekir. Aynı ekranı sırayla kullan, sonucu ekrandan doğrula. Araç yoksa engeli bildir.{chef}{quota_guidance}"
            ),
            text_elements: Vec::new(),
        });
    }

    fn save_orchestra_roles(&self, roles: &Assignments) -> std::io::Result<()> {
        let home = self.config.codex_home.as_path();
        let file = tempfile::NamedTempFile::new_in(home)?;
        serde_json::to_writer_pretty(file.as_file(), roles)?;
        file.as_file().sync_all()?;
        file.persist(home.join(PROFILE))?;
        Ok(())
    }

    fn role_picker(&mut self, draft: RoleDraft, notice: Option<String>) {
        use OrchestraPanelEvent as E;
        let mut items = Vec::new();
        for role in [
            Role::Chef,
            Role::Reasoning,
            Role::Execution,
            Role::Debugging,
            Role::Testing,
            Role::Research,
            Role::ImageGeneration,
            Role::ComputerUse,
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
        let paused = self.is_orchestra_paused() && !draft.roles.is_empty();
        let save_description = if paused {
            "Orkestra'yı yeniden etkinleştir ve seçimleri kaydet"
        } else {
            "Seçimleri kaydet; sonraki tüm işlerde kullanılır"
        };
        items.push(event_row(
            "Kaydet",
            Some(save_description.into()),
            E::Save(draft.clone()),
        ));
        let subtitle = notice.unwrap_or_else(|| match (&draft.request, paused) {
            (Some(request), true) => format!("Orkestra duraklatıldı (/model) · İstek: {request}"),
            (Some(request), false) => format!("İstek: {request}"),
            (None, true) => {
                "Orkestra duraklatıldı (/model). Etkinleştirmek için Kaydet seç.".to_string()
            }
            (None, false) => ORCHESTRA_PANEL_SUBTITLE.to_string(),
        });
        let back = E::Cancel {
            request: draft.request,
        };
        let mut params = picker("Orkestra · Rol modelleri".into(), subtitle, items, back);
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
                event_row(&model.model, None, event)
            })
            .collect();
        picker(
            format!("{} · {}", role.label(), provider.label()),
            "Model seç.".into(),
            items,
            E::Providers(draft, role),
        )
    }

    /// Open the Orkestra panel, carrying any inline `/orchestra <istek>` text into the screen.
    pub(crate) fn open_orchestra_panel(&mut self, request: Option<String>) {
        let result = self.read_orchestra_roles();
        let notice = result
            .as_ref()
            .err()
            .map(|e| format!("Atamalar okunamadı: {e}"));
        self.role_picker(
            RoleDraft {
                request: normalized_request(request),
                roles: result.unwrap_or_default(),
            },
            notice,
        );
        self.request_redraw();
    }

    /// Apply assignment changes and restore any inline prompt to the composer.
    pub(crate) fn handle_orchestra_panel_event(&mut self, event: OrchestraPanelEvent) {
        match event {
            OrchestraPanelEvent::Roles(draft) => self.role_picker(draft, None),
            OrchestraPanelEvent::Providers(draft, role) => {
                use OrchestraPanelEvent as E;
                let mut items = Vec::new();
                for provider in [Provider::Codex, Provider::Antigravity, Provider::OpenCode] {
                    let mut item = event_row(
                        provider.label(),
                        None,
                        E::Load(draft.clone(), role, provider),
                    );
                    if matches!(role, Role::Chef | Role::ComputerUse) && provider != Provider::Codex {
                        item.disabled_reason = Some("Bu rol Codex CLI gerektirir.".into());
                    } else if role == Role::Execution && provider == Provider::Antigravity {
                        item.disabled_reason = Some(
                            "Dosya yazan görevler Codex CLI veya OpenCode CLI gerektirir.".into(),
                        );
                    } else if role != Role::Execution && provider == Provider::OpenCode {
                        item.disabled_reason =
                            Some("OpenCode CLI yalnızca Execution rolü için kullanılır.".into());
                    }
                    items.push(item);
                }
                if draft.roles.contains_key(&role) {
                    let mut cleared = draft.clone();
                    cleared.roles.remove(&role);
                    items.push(event_row("Atamayı kaldır", None, E::Roles(cleared)));
                }
                self.bottom_pane.show_selection_view(picker(
                    role.label().to_string(),
                    "Sağlayıcı seç.".into(),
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
                    format!("{} · {}", role.label(), model.model),
                    "Efor seç.".into(),
                    items,
                    E::Models(draft, role, provider, models),
                ));
            }
            OrchestraPanelEvent::Save(draft) => {
                let was_paused = self.is_orchestra_paused();
                if let Err(e) = self
                    .save_orchestra_roles(&draft.roles)
                    .and_then(|()| self.set_orchestra_paused(false))
                {
                    self.role_picker(draft, Some(format!("Kaydedilemedi: {e}")));
                } else {
                    let message = if draft.roles.is_empty() {
                        "Orkestra rol atamaları kapalı."
                    } else if was_paused {
                        "Orkestra yeniden etkinleştirildi."
                    } else {
                        "Orkestra rol modelleri kaydedildi."
                    };
                    self.add_info_message(message.into(), None);
                    self.handle_orchestra_panel_event(OrchestraPanelEvent::Cancel {
                        request: draft.request,
                    });
                }
            }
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
