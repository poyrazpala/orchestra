//! Offline benchmark set loading and active-set overlay persistence for `/orchestra`.

use super::*;
use std::path::{Path, PathBuf};

pub(crate) const ACTIVE_SET_FILE: &str = "orchestra-active-set.json";
const ACTIVE_SET_VERSION: u8 = 1;
const BENCHMARK_STORE_FILE: &str = "benchmark-results.json";
const BENCHMARK_SCHEMA_VERSION: &str = "2.0";
const CHECK_CATALOG_HINT: &str = "Katalog kontrolü: ./benchmark/orchestra-benchmark check-catalog";

#[derive(Clone, Copy, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub(crate) enum BenchmarkSetKind {
    Quality,
    TokenSavings,
    Economic,
    Optimized,
}

impl BenchmarkSetKind {
    pub(crate) const ALL: [Self; 4] = [
        Self::Quality,
        Self::TokenSavings,
        Self::Economic,
        Self::Optimized,
    ];

    pub(crate) fn label(self) -> &'static str {
        match self {
            Self::Quality => "Kalite",
            Self::TokenSavings => "Token",
            Self::Economic => "Ekonomik",
            Self::Optimized => "Optimize",
        }
    }

    fn key_label(self) -> &'static str {
        match self {
            Self::Quality => "Quality",
            Self::TokenSavings => "Token",
            Self::Economic => "Ekonomik",
            Self::Optimized => "Süre ve token dengesi",
        }
    }
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) enum DraftSource {
    Manual,
    Set {
        kind: BenchmarkSetKind,
        run_id: String,
        created_at: String,
    },
}

#[derive(Clone, Debug, PartialEq, Eq, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub(crate) struct ActiveSetSnapshot {
    version: u8,
    set: BenchmarkSetKind,
    run_id: String,
    created_at: String,
    roles: Assignments,
}

impl ActiveSetSnapshot {
    pub(super) fn new(
        kind: BenchmarkSetKind,
        run_id: String,
        created_at: String,
        roles: Assignments,
    ) -> Self {
        Self {
            version: ACTIVE_SET_VERSION,
            set: kind,
            run_id,
            created_at,
            roles,
        }
    }

    pub(super) fn source(&self) -> DraftSource {
        DraftSource::Set {
            kind: self.set,
            run_id: self.run_id.clone(),
            created_at: self.created_at.clone(),
        }
    }

    pub(super) fn into_parts(self) -> (DraftSource, Assignments) {
        let source = self.source();
        (source, self.roles)
    }
}

#[derive(Debug, Deserialize)]
struct BenchmarkStoreFile {
    schema_version: String,
    run_id: String,
    created_at: String,
    profiles: BenchmarkProfiles,
}

#[derive(Debug, Deserialize)]
struct BenchmarkProfiles {
    quality: Assignments,
    token_savings: Assignments,
    economic: Assignments,
    #[serde(default)]
    optimized: Option<Assignments>,
}

#[derive(Clone, Debug, PartialEq, Eq)]
pub(crate) struct BenchmarkStore {
    pub(super) run_id: String,
    pub(super) created_at: String,
    quality: Assignments,
    token_savings: Assignments,
    economic: Assignments,
    optimized: Option<Assignments>,
}

impl BenchmarkStore {
    pub(super) fn profile(&self, kind: BenchmarkSetKind) -> Option<&Assignments> {
        match kind {
            BenchmarkSetKind::Quality => Some(&self.quality),
            BenchmarkSetKind::TokenSavings => Some(&self.token_savings),
            BenchmarkSetKind::Economic => Some(&self.economic),
            BenchmarkSetKind::Optimized => self.optimized.as_ref(),
        }
    }
}

fn validate_metadata_field(value: &str, name: &str) -> Result<(), String> {
    if value.trim().is_empty() || value.chars().any(char::is_control) {
        return Err(format!("{name} geçersiz."));
    }
    Ok(())
}

pub(super) fn validate_assignments(roles: &Assignments) -> Result<(), String> {
    if roles.iter().any(|(role, a)| {
        a.model.trim().is_empty()
            || a.model.chars().any(char::is_control)
            || a.effort
                .as_ref()
                .is_some_and(|e| e.trim().is_empty() || e.chars().any(char::is_control))
            || a.provider.refuses(*role).is_some()
            || (a.provider == Provider::OpenCode && a.effort.is_some())
    }) {
        return Err("Rol ataması geçersiz.".into());
    }
    Ok(())
}

pub(super) fn write_json_atomic<T: Serialize>(path: &Path, value: &T) -> std::io::Result<()> {
    let parent = path.parent().ok_or_else(|| {
        std::io::Error::new(std::io::ErrorKind::InvalidInput, "hedef dizin bulunamadı")
    })?;
    let file = tempfile::NamedTempFile::new_in(parent)?;
    serde_json::to_writer_pretty(file.as_file(), value)?;
    file.as_file().sync_all()?;
    file.persist(path).map_err(|err| err.error)?;
    Ok(())
}

pub(super) fn write_bytes_atomic(path: &Path, bytes: &[u8]) -> std::io::Result<()> {
    use std::io::Write;
    let parent = path.parent().ok_or_else(|| {
        std::io::Error::new(std::io::ErrorKind::InvalidInput, "hedef dizin bulunamadı")
    })?;
    let mut file = tempfile::NamedTempFile::new_in(parent)?;
    file.write_all(bytes)?;
    file.as_file().sync_all()?;
    file.persist(path).map_err(|err| err.error)?;
    Ok(())
}

fn remove_file_if_present(path: &Path) -> std::io::Result<()> {
    match std::fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(err) => Err(err),
    }
}

fn parse_manual_roles(bytes: &[u8]) -> Result<Assignments, String> {
    let roles: Assignments = serde_json::from_slice(bytes).map_err(|e| e.to_string())?;
    validate_assignments(&roles)?;
    Ok(roles)
}

pub(super) fn read_manual_roles(codex_home: &Path) -> Result<Assignments, String> {
    let bytes = match std::fs::read(codex_home.join(PROFILE)) {
        Ok(bytes) => bytes,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(Assignments::new()),
        Err(err) => return Err(err.to_string()),
    };
    parse_manual_roles(&bytes)
}

pub(super) fn read_active_set(codex_home: &Path) -> Result<Option<ActiveSetSnapshot>, String> {
    let path = codex_home.join(ACTIVE_SET_FILE);
    let bytes = match std::fs::read(&path) {
        Ok(bytes) => bytes,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => return Ok(None),
        Err(err) => return Err(err.to_string()),
    };
    let snapshot: ActiveSetSnapshot = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    if snapshot.version != ACTIVE_SET_VERSION {
        return Err(format!(
            "Desteklenmeyen aktif set sürümü: {}.",
            snapshot.version
        ));
    }
    validate_metadata_field(&snapshot.run_id, "run_id")?;
    validate_metadata_field(&snapshot.created_at, "created_at")?;
    validate_assignments(&snapshot.roles)?;
    Ok(Some(snapshot))
}

pub(super) fn read_effective_roles(codex_home: &Path) -> Result<Assignments, String> {
    if let Ok(Some(snapshot)) = read_active_set(codex_home) {
        return Ok(snapshot.roles);
    }
    read_manual_roles(codex_home)
}

pub(super) fn load_effective_draft(
    codex_home: &Path,
    request: Option<String>,
) -> (RoleDraft, Option<String>) {
    let overlay_notice = match read_active_set(codex_home) {
        Ok(Some(snapshot)) => {
            let (source, roles) = snapshot.into_parts();
            return (
                RoleDraft {
                    request,
                    roles,
                    source,
                },
                None,
            );
        }
        Ok(None) => None,
        Err(err) => Some(format!(
            "Aktif set okunamadı; manuel profil kullanılıyor: {err}"
        )),
    };
    match read_manual_roles(codex_home) {
        Ok(roles) => (
            RoleDraft {
                request,
                roles,
                source: DraftSource::Manual,
            },
            overlay_notice,
        ),
        Err(err) => {
            let notice = match overlay_notice {
                Some(overlay) => {
                    format!("{overlay} · Manuel atamalar okunamadı; Kaydet engellendi: {err}")
                }
                None => format!("Manuel atamalar okunamadı; Kaydet engellendi: {err}"),
            };
            (
                RoleDraft {
                    request,
                    roles: Assignments::new(),
                    source: DraftSource::Manual,
                },
                Some(notice),
            )
        }
    }
}

pub(super) fn save_active_set(
    codex_home: &Path,
    snapshot: &ActiveSetSnapshot,
) -> std::io::Result<()> {
    validate_metadata_field(&snapshot.run_id, "run_id")
        .and_then(|()| validate_metadata_field(&snapshot.created_at, "created_at"))
        .and_then(|()| validate_assignments(&snapshot.roles))
        .map_err(|err| std::io::Error::new(std::io::ErrorKind::InvalidData, err))?;
    write_json_atomic(&codex_home.join(ACTIVE_SET_FILE), snapshot)
}

pub(super) fn save_manual_and_clear_overlay(
    codex_home: &Path,
    roles: &Assignments,
) -> std::io::Result<()> {
    validate_assignments(roles)
        .map_err(|err| std::io::Error::new(std::io::ErrorKind::InvalidData, err))?;
    let manual_path = codex_home.join(PROFILE);
    let previous_manual = match std::fs::read(&manual_path) {
        Ok(bytes) => {
            parse_manual_roles(&bytes).map_err(|err| {
                std::io::Error::new(
                    std::io::ErrorKind::InvalidData,
                    format!("Manuel profil bozuk; üzerine yazılmadı: {err}"),
                )
            })?;
            Some(bytes)
        }
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => None,
        Err(err) => return Err(err),
    };
    write_json_atomic(&manual_path, roles)?;
    if let Err(err) = remove_file_if_present(&codex_home.join(ACTIVE_SET_FILE)) {
        // Restore the previous manual profile if clearing the overlay failed.
        let _ = match previous_manual {
            Some(bytes) => write_bytes_atomic(&manual_path, &bytes),
            None => remove_file_if_present(&manual_path),
        };
        return Err(err);
    }
    Ok(())
}

fn expand_tilde(raw: &str, home: Option<&Path>) -> Result<PathBuf, String> {
    if raw == "~" {
        return home
            .map(Path::to_path_buf)
            .ok_or_else(|| "HOME dizini bulunamadı.".into());
    }
    if let Some(rest) = raw.strip_prefix("~/") {
        return home
            .map(|dir| dir.join(rest))
            .ok_or_else(|| "HOME dizini bulunamadı.".into());
    }
    Ok(PathBuf::from(raw))
}

pub(super) fn resolve_orchestra_home() -> Result<PathBuf, String> {
    let home_dir = std::env::var_os("HOME")
        .filter(|value| !value.is_empty())
        .map(PathBuf::from);
    if let Some(raw) = std::env::var_os("ORCHESTRA_HOME") {
        let text = raw.to_string_lossy();
        let trimmed = text.trim();
        if !trimmed.is_empty() {
            return expand_tilde(trimmed, home_dir.as_deref());
        }
    }
    home_dir
        .map(|dir| dir.join(".orchestra"))
        .ok_or_else(|| "ORCHESTRA_HOME veya HOME bulunamadı.".into())
}

pub(super) fn load_benchmark_store_from_env() -> Result<BenchmarkStore, String> {
    let home = resolve_orchestra_home()?;
    load_benchmark_store(&home.join(BENCHMARK_STORE_FILE))
}

pub(crate) fn load_benchmark_store(path: &Path) -> Result<BenchmarkStore, String> {
    let metadata = match std::fs::symlink_metadata(path) {
        Ok(metadata) => metadata,
        Err(err) if err.kind() == std::io::ErrorKind::NotFound => {
            return Err("Kayıtlı benchmark dosyası bulunamadı.".into());
        }
        Err(err) => return Err(err.to_string()),
    };
    if metadata.file_type().is_symlink() {
        return Err("benchmark-results.json sembolik bağ olamaz.".into());
    }
    if !metadata.file_type().is_file() {
        return Err("benchmark-results.json normal bir dosya değil.".into());
    }
    let bytes = std::fs::read(path).map_err(|e| e.to_string())?;
    let parsed: BenchmarkStoreFile = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    if parsed.schema_version != BENCHMARK_SCHEMA_VERSION {
        return Err(format!(
            "Desteklenmeyen benchmark şema sürümü: {}.",
            parsed.schema_version
        ));
    }
    validate_metadata_field(&parsed.run_id, "run_id")?;
    validate_metadata_field(&parsed.created_at, "created_at")?;
    validate_assignments(&parsed.profiles.quality)?;
    validate_assignments(&parsed.profiles.token_savings)?;
    validate_assignments(&parsed.profiles.economic)?;
    if let Some(optimized) = &parsed.profiles.optimized {
        validate_assignments(optimized)?;
    }
    if parsed.profiles.quality.is_empty()
        && parsed.profiles.token_savings.is_empty()
        && parsed.profiles.economic.is_empty()
        && parsed
            .profiles
            .optimized
            .as_ref()
            .is_none_or(Assignments::is_empty)
    {
        return Err("Kayıtlı benchmark setleri boş.".into());
    }
    Ok(BenchmarkStore {
        run_id: parsed.run_id,
        created_at: parsed.created_at,
        quality: parsed.profiles.quality,
        token_savings: parsed.profiles.token_savings,
        economic: parsed.profiles.economic,
        optimized: parsed.profiles.optimized,
    })
}

pub(super) fn merge_with_manual(manual: &Assignments, set_roles: &Assignments) -> Assignments {
    let mut merged = manual.clone();
    for (role, assignment) in set_roles {
        merged.insert(*role, assignment.clone());
    }
    merged
}

pub(crate) fn sets_picker(
    draft: RoleDraft,
    store_result: Result<BenchmarkStore, String>,
) -> SelectionViewParams {
    use OrchestraPanelEvent as E;
    let mut items = Vec::new();
    let subtitle = match store_result {
        Ok(store) => {
            for kind in BenchmarkSetKind::ALL {
                let Some(roles) = store.profile(kind) else {
                    continue;
                };
                let description = if roles.is_empty() {
                    format!("{} · atama yok · {}", kind.key_label(), store.run_id)
                } else {
                    format!(
                        "{} · {} rol · {} · {}",
                        kind.key_label(),
                        roles.len(),
                        store.run_id,
                        store.created_at
                    )
                };
                let mut item = event_row(
                    kind.label(),
                    Some(description),
                    E::SelectSet {
                        draft: draft.clone(),
                        kind,
                        run_id: store.run_id.clone(),
                        created_at: store.created_at.clone(),
                        roles: roles.clone(),
                    },
                );
                if roles.is_empty() {
                    item.disabled_reason = Some("Bu sette rol ataması yok.".into());
                }
                items.push(item);
            }
            format!("Kayıtlı benchmark setleri (offline) · {CHECK_CATALOG_HINT}")
        }
        Err(err) => format!("Setler okunamadı: {err} · {CHECK_CATALOG_HINT}"),
    };
    items.push(event_row(
        "Manuel",
        Some("Kayıtlı düz manuel rol atamalarını önizle".into()),
        E::SelectManual(draft.clone()),
    ));
    let mut params = picker(
        "Orchestra · Kayıtlı model setleri".into(),
        subtitle,
        items,
        E::Roles(draft),
    );
    params.max_visible_rows = params.items.len();
    params.footer_hint = Some(standard_popup_hint_line());
    params
}

pub(super) fn role_picker_subtitle(
    source: &DraftSource,
    request: Option<&str>,
    paused: bool,
) -> String {
    match source {
        DraftSource::Manual => match (request, paused) {
            (Some(request), true) => format!("Orchestra duraklatıldı (/model) · İstek: {request}"),
            (Some(request), false) => format!("İstek: {request}"),
            (None, true) => {
                "Orchestra duraklatıldı (/model). Etkinleştirmek için Kaydet seç.".to_string()
            }
            (None, false) => ORCHESTRA_PANEL_SUBTITLE.to_string(),
        },
        DraftSource::Set { kind, run_id, .. } => match (request, paused) {
            (Some(request), true) => format!(
                "Orchestra duraklatıldı (/model) · Set: {} ({run_id}) · İstek: {request}",
                kind.label()
            ),
            (Some(request), false) => {
                format!("Set: {} ({run_id}) · İstek: {request}", kind.label())
            }
            (None, true) => format!(
                "Orchestra duraklatıldı (/model) · Set: {} ({run_id}). Etkinleştirmek için Kaydet seç.",
                kind.label()
            ),
            (None, false) => format!(
                "Set: {} ({run_id}) · Kaydet yalnızca aktif set snapshot dosyasını günceller.",
                kind.label()
            ),
        },
    }
}

pub(super) fn save_description(source: &DraftSource, paused: bool) -> String {
    match (source, paused) {
        (DraftSource::Manual, true) => {
            "Orchestra'yı yeniden etkinleştir ve seçimleri kaydet".into()
        }
        (DraftSource::Manual, false) => "Seçimleri kaydet; sonraki tüm işlerde kullanılır".into(),
        (DraftSource::Set { .. }, true) => {
            "Orchestra'yı yeniden etkinleştir ve aktif set snapshot'ını kaydet".into()
        }
        (DraftSource::Set { kind, .. }, false) => {
            format!(
                "{} setini aktif snapshot olarak kaydet; manuel profil korunur",
                kind.label()
            )
        }
    }
}

pub(super) fn sets_row_description(source: &DraftSource) -> String {
    match source {
        DraftSource::Manual => "Manuel profil · benchmark setlerini önizle".into(),
        DraftSource::Set { kind, .. } => {
            format!(
                "Aktif önizleme: {} · başka set veya Manuel seç",
                kind.label()
            )
        }
    }
}
