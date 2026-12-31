# AGFO Panel (panel.agfo.tr)

Laravel + Filament 5 üzerine kurulu yönetim paneli. Temeli App Store'daki
"Filament Panel" tarifi kurar; bu klasör panele eklenen AGFO dosyalarını tutar
(`overlay/` → sitenin kök dizini).

## AI

- **AI Anahtarları:** sağlayıcı anahtarları şifreli durur. Panel kendisi anahtar merkezidir ya da **Merkeze bağlan** ile başka bir panelden alır;
  bağlıyken anahtarlar burada değiştirilmez. Zamanlanmış yenileme: `php artisan ai-keys pull` (`/etc/cron.d/agfo-panel`, 10 dakikada bir).
  **Varsayılan model** panelin kendi ekranlarında kullanılır.
- **AI Test Merkezi:** model testi, geçmiş ve metin düzenleme. Hepsi panelin kendi AI motoruyla (`AiClient`) çalışır; WordPress gerekmez.
- Metin düzenleme istemleri depoda değildir. AI Manager'dan alınan JSON `php artisan ai-keys metin < dosya.json` ile yüklenir (`storage/app/ai-metin.json`).

## Şiir

**Fikirden Şiir**, **Çeviri** ve **Arşiv** panelin içinde çalışır; WordPress'e bağlanmaz. AI istekleri panelin varsayılan modeline gider.
Motor kodu depoda değildir: Poem Translator 5.5.0 dosyası `php artisan siir kur < agfo-poem-translator.php` ile `storage/app/siir/motor.php` olur,
arşiv `php artisan siir aktar < arsiv.json` ile boş tablolara alınır. Uzun işler arka planda `siir calis <no>` ile yürür (`storage/logs/siir.log`).
`php artisan siir dene` arşivi AI kullanmadan sınar. Kurmadan önce deneme: `tools/siir-dene.php`.

## Site yönetimi

`/admin/site?d=<alan adı>` (Siteler › **Yönet**): PHP sürümü ve yeniden başlatma, SSL, veritabanları. Yalnız AGFO Motor 0.2.0+ olan sunucuda çalışır;
panel sunucuda iş yapmaz, `127.0.0.1` üzerindeki motordan ister.

## Şifresiz giriş (Domain Center)

Domain Center menüsündeki **AGFO Panel** bağlantısı `/agfo/go?t=…` ile açar. Anahtar yalnız Domain Center
sunucusunda (`/etc/agfo/dc-extra-links.json`, 0600) durur; panel `.env` dosyasında yalnız SHA-256 özetini tutar
(`AGFO_SSO_HASH`, `AGFO_SSO_EMAIL`). Hatalı denemeler IP başına sınırlanır. `routes/web.php` sonuna
`require __DIR__.'/agfo.php';` eklenir.

## WordPress (WP Control Center)

**Eklentiler**, **Temalar**, **Siteler**, **Yedekler**, **WordPress kur**, **Güvenlik**, **Kurtarma**, **Snippet Editor**, **Snippet kütüphanesi** ve **İşler** ekranları WP Control Center motoruna (2.18.0+) yalnız `127.0.0.1:18829` üzerinden bağlanır.
Eklentiler ve Temalar aynı sınıftan gelir (`WpItems`): güncelleme, sürüm dağıtma, eski sürüm, kaldırma, ana site, arşiv ve ZIP yükleme tek ekrandadır; satır tıklanınca **Yönet** penceresi açılır.
Panel sunucuda root işi yapmaz. Ekranlar yalnız Tailscale cihazlarından açılır; sunucuların kendi adresleri `AGFO_TS_DENY` ile dışarıda bırakılır.
Anahtar bir kez kaydedilir: `php artisan agfo:wpcc-key < anahtar` (şifreli saklanır).

## Uygulama

```bash
cp -r overlay/. /home/panel.agfo.tr/public_html/
cd /home/panel.agfo.tr/public_html
php artisan migrate --force && php artisan optimize:clear && php artisan optimize && php artisan filament:optimize
```

`.env`, `config/` veya `routes/` değişince `php artisan optimize` yeniden çalıştırılır; yoksa eski ayar kullanılır.
`AdminPanelProvider` içinde `->spa(hasPrefetching: true)` açıktır: sayfalar arasında yalnız içerik değişir.

Panel boşta kalınca PHP kapanır ve ilk açılış 1,5 saniye sürer. `/etc/cron.d/agfo-panel-warm` 30 saniyede bir giriş sayfasını yerelden açar.

## Görünüm

Logo: `resources/views/agfo/logo.blade.php` (açık ve koyu zemine kendisi uyar), sekme simgesi `public/agfo/icon.svg`. İkisini de `AgfoServiceProvider` bağlar.

Temalar: AGFO, Sade, Okyanus, Orman, Grafit; üst çubuktaki palet düğmesinden seçilir (tarayıcı başına). Liste `App\Support\Tema`, renkler `theme.css` içindeki `--t-*` değişkenleri; Domain Center ekranları da aynı değişkenleri kullanır. Yazı-zemin kontrastı en az 4,5 olmalıdır.

Domain Center renkleri `public/css/agfo/theme.css` içindedir. `App\Providers\AgfoServiceProvider` sayfaya ekler ve ZIP yükleme sınırını 150 MB yapar;
`bootstrap/providers.php` dosyasına bir kez yazılır. `AdminPanelProvider` içinde birincil renk `Color::hex('#1f63f0')`.
