# AGFO Belgeler (agfo-docs)

Netcup sunucusunda çalışan web tabanlı Word (.docx) editörü. Editör çekirdeği açık kaynak
[SuperDoc](https://github.com/superdoc-dev/superdoc) **1.47.7** (AGPL-3.0); AI özellikleri AGFO AI Editor'deki
işlemlerle aynıdır ve AI Manager üzerinden çalışır.

| | |
|---|---|
| Sunucu | Netcup (agfocert.net, 62.83.69.214) |
| Port | 8834 (HTTPS, CyberPanel sertifikası) |
| Uygulama | `/opt/agfo-docs` |
| Belgeler ve ayarlar | `/var/lib/agfo/docs` (`files/`, `versions/`, `trash/`, `panel-config.json`) |
| Menü | CyberPanel → AGFO Belgeler (yalnız yönetici, jetonla giriş) |

## Kurulum

Package Runner'a `agfo-docs-1.1.0.zip` yükleyin ya da:

```bash
bash install.sh
```

Ortam değişkenleri (isteğe bağlı): `AGFO_DOCS_PORT`, `AGFO_DOCS_BIND`, `AGFO_DOCS_HOST`, `AGFO_DOCS_CERT`,
`AGFO_DOCS_KEY`, `AGFO_DOCS_AIM_URL` (varsayılan `https://agfo.app`), `AGFO_DOCS_OPEN_PORT=0` (portu dışa açma).

İlk şifre kurulum çıktısında yazar (`/var/lib/agfo/docs/panel-initial-password`). Şifre panelden (⚙ Ayarlar) değiştirilince bu dosya silinir.

## AI bağlantısı

Metin işleri (İçerik, Denetim, Çeviri, Sohbet) **AGFO Panel**'in AI motoruyla çalışır: `https://panel.agfo.tr/ai/v1`,
uygulama anahtarı `agfoap.…`. Panel aynı sunucudaysa (`/home/panel.agfo.tr/public_html`) kurulum anahtarı
`php artisan ai-keys app "AGFO Belgeler"` ile kendisi alır ve istekleri 127.0.0.1 üzerinden gönderir. Uygulama, panelde
AI Anahtarları › Uygulamalar tablosunda görünür ve oradan kapatılabilir. Panel başka sunucudaysa anahtar ⚙ Ayarlar'dan girilir
ve o sunucunun adresi panelde `php artisan ai-keys servers <ip>` ile izinli olmalıdır.

Ortam değişkenleri: `AGFO_DOCS_PANEL_DIR`, `AGFO_DOCS_PANEL_URL`.

**Ses** sekmesi AI Manager'ın `speech-quick` ucunu kullanır (panelde seslendirme yok). AI Manager anahtarı sırası: Ayarlar →
`AGFO_DOCS_AIM_KEY` → Firewall AI bağlantısı. Panel anahtarı yoksa metin işleri de AI Manager'a gider.

## Kaldırma

```bash
bash uninstall.sh                      # tam kaldırma (belgeler dahil)
AGFO_KEEP_CONFIG=1 bash uninstall.sh   # belgeler ve ayarlar kalır
AGFO_UNINSTALL_BACKUP=1 bash uninstall.sh
```

## Lisans

SuperDoc AGPL-3.0'dır (`app/static/vendor/superdoc/LICENSE`). Bu araç SuperDoc'u değiştirmeden kullanır; kaynak kodu
bu depodadır. SuperDoc 2.x sürümleri kapalı kaynak bir DOCX motoruna (`@superdoc/docx-engine`) bağlı olduğu için
tamamen açık kaynak olan 1.x hattı seçildi.
