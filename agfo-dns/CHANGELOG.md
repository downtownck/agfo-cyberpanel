# Changelog

## 1.1.1 — 2026-12-03

- Kendi alan adıyla yayın: Domain Center https://agfo.net.tr üzerinden de açılır (OpenLiteSpeed vekili → https://127.0.0.1:8827; vhost'ta `# agfo-domain-center:start/end` işaretli blok). 8827 doğrudan erişim sürer.
- Vekil arkasında istemci adresi `X-Forwarded-For`'un son değerinden alınır (yalnız loopback'ten gelen isteklerde); giriş denemesi kilidi ve oturumlar gerçek ziyaretçiye göre çalışır.
- Yeniden kurulum `public_url`'i ezmez; `AGFO_DNS_PUBLIC_URL` ile değiştirilebilir.

## 1.1.0 — 2026-12-01

- Menüden tıklayınca Poweradmin'e otomatik giriş (ikinci şifre sorulmaz).

## 1.0.1 — 2026-12-01

- Panel alan adı ve sertifika seçiminde önce agfocert.net / agfo.app (sunucu adı en sona).

## 1.0.0 — 2026-12-01

- İlk sürüm: Poweradmin 4.4.3 + AGFO ön panel (port 8827).
