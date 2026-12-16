# Changelog

## 1.4.3 — 2026-12-16

- `agfo-dc-ssh add`: sunucu önce kaydedilir (düğme hemen görünür); bağlantı denemesi takılırsa hata dökümü yerine Tailscale SSH uyarısı verilir.

## 1.4.2 — 2026-12-16

- **Düzeltme (1.4.0/1.4.1 Domain Center'ı bozuyordu):** yeniden kurulum `config/settings.php`'yi düz Poweradmin şablonuyla ezip Domain Center ayarlarını (agfo modülü, tema, ad sunucuları) siliyor ve bütün ağacın sahipliğini root yapıyordu. Artık var olan settings.php'ye dokunulmaz (her kurulumda `config/settings.php.bak-*` yedeği, son 5 tutulur); sahiplik/izin yalnız Poweradmin ilk kez indirildiğinde ayarlanır. Bozulan kurulum `tools/agfo-dns-onarim` paketiyle son agfo-dc-update yedeğinden geri yüklenir.

## 1.4.1 — 2026-12-16

- Kurulum Package Runner'dan "root mysql erisimi yok" hatasıyla duruyordu (Runner HOME'u /root değil). Kurulum artık HOME=/root ile `/root/.my.cnf`'i, o da yoksa CyberPanel'in `/etc/cyberpanel/mysqlPassword` dosyasını kullanır; şifre geçici 0600 dosyada durur, iş bitince silinir.

## 1.4.0 — 2026-12-16

- SSH Terminal'e ek sunucular: Netcup ve Hetzner dışındaki makineler (ör. İspanya'daki **agspain**) Tailscale üzerinden doğrudan ssh ile açılır. Kayıt `agfo-dc-ssh add <ad> <host> --label <Etiket>`; Tailscale makine adı 100.x adresine çevrilir, Domain Center'ın kendi anahtarı (`/etc/agfo/dc-ssh/id_ed25519`) sunucuya bir kez şifre sorularak yetkilendirilir. Kayıtlar `/etc/agfo/dc-ssh-hosts.json` (sır içermez).
- `/agfo/term/hosts`: terminal sunucu listesi.

## Araç menüsü eşitleyicisi — 2026-12-11

- AGFO Remote (ve Ayarlar ekranı) `remote.agfo.net.tr` üzerinden Domain Center içinde açılır (`agfocert.net:8832` → `remote.agfo.net.tr`).

## 1.3.0 — 2026-12-10

- Amazon SES girişi: `/agfo/smtp/save|test|remove|status`. Şifre panelin ön kapısından doğrudan Postfix'e yazılır (0600), PHP'ye ve kayıtlara geçmez. Amazon girişi kabul etmeden hiçbir ayar değişmez; hata olursa eski ayar geri yüklenir.

## 1.2.1 — 2026-12-10

- Panel kilitlenmesi düzeltildi: sessiz kalan tek bir bağlantı (ör. internet tarayıcısı) TLS el sıkışmasında bütün paneli durdurabiliyordu. El sıkışma artık bağlantının kendi iş parçacığında ve 10 sn sınırla yapılır; başlık beklemesi 75 sn ile sınırlı.
- Bekçi: `agfo-dns-watch.timer` dakikada bir paneli yoklar, yanıt yoksa yeniden başlatır.
- Servis durdurma süresi 10 sn ile sınırlandı.

## 1.2.0 — 2026-12-03

- SSH Terminal Domain Center içinde (çerçevesiz): `/agfo/term/open|read|write|resize|close`. Kapı, seçilen sunucunun AGFO SSH Terminal'ine sunucu tarafında WebSocket ile bağlanır (menü jetonu tarayıcıya gitmez); tarayıcı düz HTTPS ile uzun yoklama yapar. Oturum Domain Center oturumuna bağlıdır, kişi başı en çok 6 terminal, 15 dk hareketsizlikte kapanır.

## 1.1.3 — 2026-12-03

- Menü bağlantısıyla (`?t=`) giriş, CyberPanel'den açılınca da oturumu korur: çerez açılış sayfasında yazılır, yönlendirmeyi sayfa yapar (SameSite=Strict çerez 302 zincirinde gönderilmiyordu).
- Araç menüsü eşitleyicisi: Firewall AI `firewall.agfo.net.tr` üzerinden Domain Center içinde açılır; SafeGuard menüden kaldırıldı (AGFO Security'ye taşındı).

## 1.1.2 — 2026-12-03

- Domain Center sayfaları agfo.net.tr alt alan adlarındaki AGFO araçlarını sağ panelde (çerçeve) gösterebilir: CSP `frame-src 'self' https://*.agfo.net.tr`. Başka adresler çerçevede açılamaz.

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
