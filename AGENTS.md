# Codex sürüm güncellemeleri

- Kullanıcı Codex’i güncellemek istediğinde resmî kararlı CLI sürümünü npm’deki `@openai/codex@latest` üzerinden doğrula ve `./codex-orchestra --update` ile Orchestra’yı da aynı sürüme getir.
- Orchestra’nın `/orchestra` panelini, kayıtlı rol atamalarını ve terminaldeki `codex` bağlantısını koru. Resmî sürüm TUI kaynak düzenini değiştirdiyse yerel yamayı uyarla, testleri çalıştır ve güncellemeyi tekrar dene.
- Yüklemeden önce derlenen sürümü doğrula. Başarılı yüklemeden sonra etkileşimli zsh’de `codex --version` çıktısını ve `/orchestra` panelini kontrol et. Derleme veya uyumluluk hatasında mevcut kurulumla devam et ve engeli bildir.
