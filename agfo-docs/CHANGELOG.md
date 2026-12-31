# AGFO Belgeler (agfo-docs) — değişiklikler

## 1.0.0 — 2026-12-31
- İlk sürüm: SuperDoc 1.47.7 (AGPL-3.0) tabanlı web Word (.docx) editörü, Netcup, port 8834.
- Belgeler: yükle, yeni, kaydet (Ctrl+S, 90 sn otomatik kayıt), indir, yeniden adlandır, sil (çöp kutusu), sürüm geçmişi (son 30) ve geri yükleme.
- Kipler: Düzenleme, Öneri (değişiklik izleme), Görüntüleme.
- AI paneli (AI Manager `/editor/*` uçları): İçerik işlemleri, Denetim dili, Çeviri, Sohbet, Sesli oku. AI Manager anahtarı tarayıcıya gitmez; sunucu çağırır.
- Güvenlik: PBKDF2 şifre, CyberPanel menüsünden jetonla giriş, IP kilidi, CSRF başlığı, Origin denetimi, sıkı CSP.
