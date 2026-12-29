# AGFO Uptime

[Uptime Kuma](https://github.com/louislam/uptime-kuma) 2.5.13; Netcup ve Hetzner'ı dışarıdan izler. Kurulu olduğu yer: **agspain** (1 GB RAM, 5 GB disk).

- Docker yok; kendi Node.js kopyasıyla (`/opt/agfo-uptime/node`) çalışır, sisteme Node kurmaz.
- `127.0.0.1:3001` dinler. Ekran yalnız Tailscale içinden: `https://<makine>.<tailnet>.ts.net:8443` (`tailscale serve`).
- İlk açılışta kullanıcı adı ve şifre Kuma ekranında belirlenir.
- İlk liste `/opt/agfo-uptime/config/targets.json` dosyasından gelir (örnek: `config/targets.example.json`). Yalnız veritabanında izleyici yokken yüklenir; sonrası Kuma ekranından yönetilir.
- Ters modlu izleyiciler (`upside_down`): kapalı kalması gereken port açılırsa uyarır.
- Güncelleme: `install.sh` yeniden çalıştırılır; veriler (`/var/lib/agfo-uptime`) korunur.
- CyberPanel sunucusu değildir. Bağlantı Netcup'ta `/etc/agfo/dc-extra-links.json` ile AGFO Panel ve Domain Center menüsüne eklenir.

Kaldırma: `bash /opt/agfo-uptime/uninstall.sh` (`AGFO_KEEP_CONFIG=1` verileri korur).
