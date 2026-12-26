# AGFO Deploy Center

Netcup üzerinde çalışır. İki sunucudaki (Netcup yerel, Hetzner SSH) tüm WordPress sitelerinin eklenti ve temalarını envanterler, her sürümü git + ZIP olarak arşivler ve seçilen sürümü yalnızca eklentinin kurulu olduğu sitelere sırayla dağıtır (önce agfo.dev).

- Panel: `https://agfocert.net:8829/` (CyberPanel menüsü → AGFO Deploy Center, yalnızca yönetici)
- CLI: `agfo-deploy scan | list [--theme] | show | upload | plan | deploy --yes | remove --sites a,b --yes | rollback | approve | reject | jobs` (tema için `--theme`)
- Arşiv: `/var/lib/agfo/deploy-center/archive/{repo,zips,index.json}`
- Site ajanı: Netcup `/opt/agfo-deploy-center/agent.py`, Hetzner `/opt/agfo-deploy-center-agent/agent.py`

## Dağıtım güvenliği
Paket doğrulama (başlık sürümü + içerik özeti) → yedek (site başına son 5) → atomik klasör değişimi → LiteSpeed önbellek temizliği → sağlık kontrolü (ana sayfa, wp-login, yeni fatal satırları) → hata varsa otomatik geri alma ve SafeGuard `site_diag`. Başarılı dağıtımdan sonra SafeGuard bütünlük taraması yenilenir.

## SafeGuard ile iş bölümü
Site listesi, bütünlük tabanı, tanı ve Fail-Safe kurtarma SafeGuard Server'da kalır; Deploy Center bunları konsol köprüsü üzerinden çağırır, kendi kopyasını tutmaz.

## Kurulum
```
bash install.sh
```
Ortam değişkenleri: `AGFO_DC_PORT` (8829), `AGFO_DC_BIND`, `AGFO_DC_HOST`, `AGFO_DC_CERT`, `AGFO_DC_KEY`, `AGFO_DC_OPEN_PORT` (1 = portu dışarıya aç).

## Kaldırma
```
bash uninstall.sh                       # arşiv korunur
AGFO_PURGE_ARCHIVE=1 bash uninstall.sh  # arşiv dahil
```

## Güvenlik ve AGFO Panel bağlantısı (2.6.0)
- `agfo-deploy guard` durum; `agfo-deploy guard install|enable|disable|remove --server <sunucu> --site <alan>`.
- Koruma dosyası: kurulumda `AGFO_GUARD_FILE=<dosya>` ile verilir, depoya konmaz.
- Yerel API: `127.0.0.1:18829`, `Authorization: Bearer <anahtar>`. Anahtar ilk kurulumda `local-api-key` dosyasına yazılır; panele kaydedildikten sonra silinir.
- Panele erişim: `agfo-deploy access` durum; `agfo-deploy access tailscale --deny <sunucuların Tailscale adresleri>` yalnız kişisel cihazlar; `agfo-deploy access all` herkes (şifreyle). SSH'tan her zaman değiştirilebilir.
