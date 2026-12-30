# AGFO Kayıtlar

Bütün AGFO sitelerindeki form kayıtlarını (AGFO Native Forms) tek ekranda gösterir ve işletir.

- Adres: `https://is.agfo.net.tr/kayitlar/` (Pano hesabıyla giriş; Pano açıksa ayrıca şifre sorulmaz)
- AGFO Panel'de **Uygulamalar › Kayıtlar** (`https://panel.agfo.tr/admin/kayitlar`): panelin kendi sayfası, ayrıca giriş istemez. Kurulum dosyaları panele kopyalar; yerel bağlantı anahtarı panelin şifreli ayarlarında durur. Panel yeniden kurulursa bu paketi bir kez daha çalıştırın.
- Yönetici, Domain Center menüsündeki **Kayıtlar** ile şifresiz girer. Bağlantı anahtarı `/var/lib/agfo-records/config.json` içindedir (`menu_key`); silinip yeniden kurulursa yenilenir ve eski oturumlar kapanır.
- Sunucu: yalnız Netcup. Yeni dış port yok; servis `127.0.0.1` üzerinde ilk boş iç portu kullanır (18150-18199), OpenLiteSpeed üzerinden yayınlanır.
- Kayıtlar kendi sitelerinde kalır. Servis her siteye o sitenin anahtarıyla imzalı istek gönderir (NIF 6.5+).
- Kurulum, Netcup ve Hetzner'daki NIF 6.5+ kurulu sitelerde **Panel bağlantısı**nı açar. Her gece yeni siteler eklenir.
- Yetki: kişi ilk girişte hiçbir şey görmez; yönetici **Yetkiler** sayfasından site ve kayıt türü açar.
- Kalıcı silme ve ayar değişikliği buradan yapılamaz.

## Kurulum
Package Runner'a `agfo-records-<sürüm>.zip` yüklenir ya da `bash install.sh`.

Ortam değişkenleri: `AGFO_REC_HOST`, `AGFO_REC_PORT`, `AGFO_REC_ADMIN`, `AGFO_REC_SYNC=0`.

## Komutlar
`agfo-kayitlar` siteleri yeniden tarar, `agfo-kayitlar list` bağlı siteleri listeler.

## Kaldırma
`bash /opt/agfo-records/uninstall.sh` (`AGFO_KEEP_CONFIG=1` yetkileri bırakır). Sitelerdeki bağlantıyı da kapatır, kayıtlara dokunmaz.

## Geliştirme
`app/static` değişince `python3 tools/panel-build.py` panel kopyasını (`panel/public`) yeniler.
