# Changelog

## 3.1.2 — 2026-12-03

- Paket çalışırken inceleme sayfası 3 sn'de bir kendiliğinden yenilenir (kaydırma konumu korunur); ana sayfadaki liste de çalışan iş varken 5 sn'de bir yenilenir. Önceden yalnız elle "Refresh" vardı.

## 3.1.1 — 2026-12-01

- Kurulum, settings.py/urls.py kayıtlarını tek tırnaklı yazımda da tanır (Hetzner'da çift kayıt CyberPanel'i 500'e düşürüyordu; kurulum geri alındı).

## 3.1.0 — 2026-12-01

- Netcup ve Hetzner kopyalari tek surumde birlestirildi (iki sunucuda ayni kod).
- Sayfadaki elle eklenmis token'li kisayol linkleri kaldirildi.
- Calistirma koprusu (agfo-package-runner-exec) Python surumune gecti: paket hash dogrulamasi, izole calisma alani, ZIP yol kontrolu.
