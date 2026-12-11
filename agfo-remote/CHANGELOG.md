# AGFO Remote — Değişiklikler

## 1.0.0 — 2026-12-11
- İlk sürüm: MeshCentral 1.3.x tabanlı uzaktan yönetim (Netcup, HTTPS 8831).
- Node.js LTS kendi dizinine kurulur (sistem paketi yok), SHA-256 doğrulanır.
- Giriş anahtarı (MeshCentral `loginKey`): anahtarsız istek 404; CyberPanel menüsü anahtarlı linki yalnızca yöneticiye gösterir.
- Zorunlu 2FA, en az 12 karakter şifre, yeni hesap kaydı kapalı, 60 dk boşta kalma sınırı.
- AGFO markalı Windows ajanı (AGFO Remote Agent), uzak masaüstünde gizlilik çubuğu.
- Günlük sertifika eşitleme, MeshCentral günlük yedeği (14 gün), manifest + izsiz kaldırma.
