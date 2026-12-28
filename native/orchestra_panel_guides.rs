//! Static, role-aware model family suggestions shown in the `/orchestra` provider picker.

use super::Role;

pub(super) fn role_model_guide(role: Role) -> &'static str {
    match role {
        Role::Chief => {
            "Seninle bu model konuşur. Öneri: planlama Astra/Carbon/Opus · çok adımlı kod Neon."
        }
        Role::Reasoning => "Öneri: derin planlama Astra/Carbon/Opus · çok adımlı kod Neon.",
        Role::Execution => {
            "Öneri: dar kapsamlı kod Helium/Sonnet · kısa yüksek hacimli metin Luna."
        }
        Role::Debugging => "Öneri: karmaşık teşhis Neon/Carbon/Opus.",
        Role::Testing => "Öneri: test tasarımı Neon · dar kapsamlı test Helium/Sonnet.",
        Role::Research => "Öneri: kaynak araçlarıyla sentez Astra/Carbon/Opus.",
        Role::ImageGeneration => "Gerçek görsel üretim aracını kontrol et.",
        Role::ComputerUse => "Gerçek arayüz aracını kontrol et.",
        Role::SoundEngineer => "Öneri: sesi yalnız Gemini duyar · Neon.",
        Role::VideoEngineer => "Öneri: videoyu yalnız Gemini izler · Neon.",
    }
}

pub(super) fn provider_picker_subtitle(role: Role) -> String {
    format!("Sağlayıcı seç. {}", role_model_guide(role))
}
