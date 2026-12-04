# AGFO Panel (panel.agfo.tr)

Laravel + Filament 5 üzerine kurulu yönetim paneli. Temeli App Store'daki
"Filament Panel" tarifi kurar; bu klasör panele eklenen AGFO dosyalarını tutar
(`overlay/` → sitenin kök dizini).

## AI (AI Manager bağlantısı)

- **AI Bağlantısı:** AI Manager kurulu WordPress sitesinin adresi ve bağlantı
  anahtarı (`agfoed.…`, AI Manager › AI Editor bağlantısı sayfasında oluşturulur).
  Anahtar panel veritabanında şifreli saklanır, ekrana geri basılmaz.
- **AI Editör:** AI Manager Editor API (`/wp-json/agfo-ai/v1/editor/*`) ile
  dönüştürme (şablon, dil, uzunluk, ton, model) ve metin üzerine sohbet.
  Sağlayıcılar, API anahtarları ve modeller AI Manager'da kalır.

## Uygulama

```bash
cp -r overlay/. /home/panel.agfo.tr/public_html/
cd /home/panel.agfo.tr/public_html
php artisan migrate --force && php artisan optimize:clear && php artisan filament:optimize
```
