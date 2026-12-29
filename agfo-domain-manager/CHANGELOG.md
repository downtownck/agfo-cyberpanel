## 0.8.11 — 2026-12-30

- Korunan kutular: `/etc/agfo/korunan-kutular.json` listesindeki adresler silinemez; listelerde `protected` alanı döner. Liste okunamazsa silme durur.
- 0.8.10'un tüm işlevleri korunur.

## 0.8.10 — 2026-12-29

- Giden kopya: 25. porttan gelen mail, göndereni bizim adresimiz görünse de kopyalanmaz (yönlendiren sunucular göndereni değiştirebiliyor). 587 ve 465'ten gönderilenler önceki gibi kopyalanır.
- 0.8.9'un tüm işlevleri korunur.

## 0.8.9 — 2026-12-29

- `POST /mail/accounts` `op=sent-copy`: Purelymail'de duran bir kutudan gönderilen maillerin kopyası tek adrese gider; hedef boşsa durur. `op=sent-copies` kayıtları listeler.
- Gönderilmiş klasörü dakikada bir, salt okunur açılır. Yalnız kayıttan sonra gönderilenler, birer kez gider; Bcc satırı çıkarılır; hedef zaten alıcıysa yeniden gitmez.
- Uygulama şifreleri yalnız root'un okuduğu dosyada durur; listelenmez, kayda yazılmaz.
- 0.8.8'in tüm işlevleri korunur.

## 0.8.8 — 2026-12-29

- `POST /mail/accounts` `op=routes`: sunucudaki gelen yönlendirmeler ve giden kopyalar.
- `op=route-in`: bir adrese gelen postayı en çok 20 adrese yönlendirir; `keep` ile kutuda da kalır; `*@alan` kutusu olmayan bütün adresleri toplar. Hedef boşsa kaldırır. Maili başka yerde olan alan adı bu sunucuya alınmaz.
- `op=route-out`: bir kutudan gönderilen her postanın gizli kopyası tek adrese gider (Postfix `sender_bcc_maps`).
- CyberPanel yönlendirme tablosu ya da düz Postfix haritası kullanan sunucularda çalışır; başka satırlara dokunmaz.
- 0.8.7'nin tüm işlevleri korunur.

## 0.8.7 — 2026-12-27

- `POST /mail/accounts` `op=webmail-purelymail`: Purelymail'deki kutu için tek kullanımlık SnappyMail giriş bağlantısı. Şifre stdin ile gider; komut satırına, kayda yazılmaz.
- AGFO SSO eklentisi 1.1: Purelymail kutularını imap/smtp.purelymail.com'a bağlar; sertifika doğrulanır. Kendi kutularımız değişmez.
- 0.8.6'nın tüm işlevleri korunur.

## 0.8.6 — 2026-12-27

- `POST /mail/accounts` `op=all`: sunucudaki bütün adresler (boyutla) ve adres açılabilecek alan adları tek yanıtta.
- 0.8.5'in tüm işlevleri korunur.

## 0.8.5 — 2026-12-27

- `op=probe` deneme mailini `127.0.0.1:25` üzerinden verir; yerel sendmail için konan izinli alıcı sınırına takılmaz.

## 0.8.4 — 2026-12-27

- `op=list` alan adının kendi mail adını (`mail_host`) da döndürür (AGFO Webmail 1.1.0 hazırladıysa).
- `op=probe`: var olan adrese sunucu içinden deneme maili; geliş süresi ve DKIM imzası döner, mail silinir.
- 0.8.3'ün tüm işlevleri korunur.

## 0.8.3 — 2026-12-10

- Panel kilitlenmesi düzeltildi: sessiz kalan tek bir bağlantı TLS el sıkışmasında bütün paneli durdurabiliyordu. El sıkışma artık bağlantının kendi iş parçacığında, 10 sn sınırla yapılır.

## 0.8.2 — 2026-12-03

- **Tek tıkla webmail**: `POST /mail/accounts` `op=webmail` mevcut bir adres için yaklaşık 10 saniye geçerli, tek kullanımlık SnappyMail giriş bağlantısı döndürür. Sunucudaki `/etc/agfo/webmail.json` ayarına göre site kullanıcısı olarak `agfo-sso.php` çalıştırılır; adres şifresi bilinmez, Dovecot yönetici kullanıcısı (`agfo_webmail`) kullanılır. Webmail kurulu olmayan sunucuda açık hata verir.
- `webmail/`: SnappyMail eklentisi (agfo-sso), SSO betiği, AGFO teması ve kurulum notları (webmail.agfo.app).
- 0.8.1'in tüm işlevleri korunur.

## 0.8.1 — 2026-12-03

- **Mail hesabı açılamıyordu (cyberpanel çıkış 2)**: üretilen şifre `-` ile başlayınca CyberPanel'in argparse'ı onu seçenek sanıp komutu reddediyordu. Mail kurulumu DNS'i yazdıktan sonra hesap adımında duruyordu (agfomail.com, 2026-12-03). Şifre artık `--password=<şifre>` biçiminde tek argüman olarak verilir; mail kurulumu ve Mail adresleri (ekle, şifre) aynı biçimi kullanır. Testler bunu denetler.
- 0.8.0'ın tüm işlevleri korunur.

## 0.8.0 — 2026-12-03

- **Mail adresleri**: yeni `mailboxes.py` ve `POST /mail/accounts` ucu (`op`: list, create, password, delete; `server`: netcup/hetzner). Hetzner'da aynı modül `mailbox` uzak eylemiyle çalışır.
- Şifre formda yazılabilir (en az 12 karakter, ASCII, boşluksuz) ya da boş bırakılırsa üretilir. Şifre yanıtta bir kez döner; iş kaydına, dosyaya veya loga yazılmaz. Uzak çağrıda yalnız `mailbox` ve `credential` eylemleri şifre taşıyabilir.
- Ekleme, şifre ve silme açık onay ister (CREATE-MAILBOX, CHANGE-MAILBOX-PASSWORD, DELETE-MAILBOX). Netcup'ta mail işleriyle aynı imzalayıcı kilidini kullanır.
- CyberPanel komutu OpenDKIM KeyTable/SigningTable dosyalarını değiştirirse önceki hali geri yazılır ve OpenDKIM yeniden yüklenir.
- Silme CyberPanel'in kendi davranışıyla Maildir'i diskte bırakır; adres yeniden açılırsa mailler geri gelir.
- 0.7.7'nin tüm işlevleri korunur.

## 0.7.7 — 2026-12-03

- **DKIM anahtar klasörü izni**: klasör 0o750 ile açılıyordu ama işlem umask 077 ile çalıştığı için 700 kalıyor, OpenDKIM grubu anahtarı okuyamıyordu. "can't load key … Permission denied" ile giden mail 4.7.1 olarak reddediliyordu. İzin açıkça 750 yapılır, eskiden 700 kalmış klasörler bir sonraki kurulumda onarılır.
- **pdnsutil göreli adlar**: pdnsutil 4.8 kayıt kümesi adını bölgeye göre göreli bekliyor; mutlak ad verilince `alan.adi.alan.adi` gibi kayıt oluşuyordu. Ad bölgeye göre göreli yazılır (`@` = apex), bölge dışındaki ad reddedilir.
- 0.7.6'nın tüm işlevleri korunur.

## 0.7.6 — 2026-11-30

- Panel ve yerel planlayıcı başlığında sürüm sabit "0.7.1" yazılıydı; 0.7.2–0.7.5 kurulu olduğu halde başlık eski sürümü gösteriyordu. Başlık artık kurulu `VERSION` dosyasından doldurulur; sayfalarda sabit sürüm kalmadığını bir test denetler.
- 0.7.5'in tüm işlevleri korunur.

## 0.7.5 — 2026-11-30

- **Mail yok DNS incelemesi**: 0.6.2'den beri Hetzner eşi Tailscale adıyla/adresiyle tanımlı; inceleme ise eşin ns2'nin genel IP'si olmasını bekleyip "Configured DNS peer differs from the public secondary" hatasıyla duruyordu. Artık eş farklıysa SSH kimliği sorulur ve yalnız Hetzner ikincili olduğunu kanıtlarsa devam edilir.
- 0.7.4'in tüm işlevleri korunur.

## 0.7.4 — 2026-11-30

- Netcup'ta yeni site: CyberPanel bazı alan adlarının (ör. .tr) bölgesini kendi varsayılanı ns1/ns2.<alan adı> ile açıyor, araç da bölgeyi "AGFO NS çifti yok" diye reddedip yarım bırakıyordu. Bu işlemin az önce açtığı bölgede yalnız bu varsayılan çift görülürse apex NS ve SOA ns1/ns2.agfocert.net yapılır; diğer kayıtlara dokunulmaz. İmzalı ya da başka NS'li bölge değiştirilmez.
- Netcup'ta DNS adımı yarım kalan site yönetim kaydına alınır. Aynı plan yeniden uygulanınca site yeniden açılmaz, bölge kurulumu kaldığı yerden tamamlanır.
- 0.7.3'ün tüm işlevleri korunur.

## 0.7.3 — 2026-11-30

- Yönlendirme doğrulaması: hedef yalın alan adı olduğunda (https://cemalkara.com) curl adresin sonuna "/" ekliyor, doğrulama 301 aldığı halde başarısız sayıyordu. Adresler karşılaştırılmadan önce normalleştirilir.
- Yeni AGFO DNS bölgelerinde SOA kaydı açıkça yazılır (ns1.agfocert.net, hostmaster.agfocert.net, tarih seri numarası). Netcup PowerDNS varsayılanı "a.misconfigured.dns.server.invalid" bırakıyordu.
- 0.7.2'nin tüm işlevleri korunur.

## 0.7.2 — 2026-11-30

- Site açılmadan önce seçilen PHP'nin `lsphp` ikilisi denetlenir. Hetzner'da `lsphp84` klasörü var ama ikilisi yok; CyberPanel vhost'u yine de yazıyor ve PHP 403 veriyordu. Artık işlem başlamadan durur ve kurulu sürümleri söyler.
- Yeni açılan sitede web adımı başarısız olursa site yönetim kaydına alınır. Aynı plan yeniden uygulanınca "yönetilmeyen site" engeline takılmaz; Hetzner'da bekleyen AGFO DNS kurulumu (Netcup MASTER + Hetzner ikincil) da tamamlanır.
- **AGFO DNS'e al / Hetzner yeni bölge**: Hetzner'daki PowerDNS 4.5'te `set-master` komutu yok; bölge ikincile çevrilirken birincil adresi yazılamıyor ve işlem duruyordu. Artık `change-secondary-zone-primary` kullanılır; adım başarısız olursa bölge eski türüne döndürülür.
- Hetzner'dan ve iş kuyruğundan gelen engel nedenleri artık yalnız "Blocked" diye değil, gerçek kısa açıklamasıyla görünür.
- İşlem ekranındaki eski "WordPress ve silme: yalnız plan" notu kaldırıldı.
- 0.7.1'in tüm işlevleri korunur.

## 0.7.1 — 2026-11-30

- **Hetzner'da yeni alan adı** artık yalnız hosting açmaz: Netcup'ta MASTER bölge (A → Hetzner, www CNAME, seçildiyse Mail yok kayıtları, ns1/ns2.agfocert.net), Hetzner'da CyberPanel'in açtığı yerel bölge yedeklenip Netcup'un ikincili yapılır, ardından DNS eşitleme işi başlar.
- **Pasifleştir / sil**: varsayılan pasifleştirme dosyaları silmeden kenara alır ve bakım sayfası gösterir; "Geri aç" eski hale döndürür. Kalıcı silme alan adını ve "SİL"i yazmayı ister; önce site arşivi ve veritabanı dökümleri alınır (30 gün), sonra CyberPanel silmesi yapılır ve geriye kalan veritabanı, mail kutusu ve DNS bölgesi ölçülüp raporlanır. İsteğe bağlı ns1 + ns2 bölge silme (yedekli). Korumalı alan adları silinemez; ek liste `config.json` → `protected`.
- 0.7.0'ın tüm işlevleri korunur.

## 0.7.0 — 2026-11-30

- **WordPress kur** artık gerçek kurulum yapar (Netcup yerel, Hetzner doğrulanmış SSH ile): plan (PHP, site kullanıcısı, mevcut dosyalar), mevcut dosyaları silmeden arşive taşıma, CyberPanel veritabanı + yeni bilgilerle bağlantı doğrulaması, wp-cli site kullanıcısı ve sitenin lsphp'siyle, `admin` olmayan rastgele yönetici, şifre yalnız stdin ve bir kez ekranda, kalıcı bağlantılar, saat dilimi, arama motoru kapalı başlangıç, CyberPanel izin düzeni, HTTPS doğrulaması. Hata olursa veritabanı silinir ve eski dosyalar geri konur.
- **AGFO DNS'e al**: mevcut alan adının kayıtları eski sağlayıcının dışa aktarımından ve canlı sorgudan okunur, çelişkiler işaretlenir; Netcup'ta MASTER bölge (ns1/ns2.agfocert.net, geçiş TTL 300, ALSO-NOTIFY/ALLOW-AXFR-FROM Hetzner), Hetzner'daki eski yerel bölge yedeklenip Netcup'un ikincili yapılır; eski sağlayıcı / ns1 / ns2 kayıt kayıt karşılaştırılır. NS değişikliği kullanıcıya bırakılır.
- Hetzner uzak işlemleri artık gerçek hata metnini döndürür.
- 0.6.1'in tüm işlevleri korunur.
## 0.6.2 — 2026-11-30

- Tailscale SSH geçişinde mevcut anahtarın farklı adla kayıtlı olması desteklenir. Açıkça ayarlanmış sunucu anahtarı adı korunur; yalnız tanınmayan kayıt durumunda kayıtlı eski hedef, Tailscale adresi ve ns2 adı sınırlı olarak değerlendirilir.
- Değişmiş sunucu anahtarı veya makine kimliği, kimlik doğrulama hatası ve bağlantı hatasında başka adla devam edilmez. Sıkı SSH doğrulaması korunur; güvenilir anahtar dosyaları değiştirilmez.
- SSH hatasının gerçek sınıfı kaybolmaz: anahtar kaydı, değişmiş anahtar, oturum yetkisi, bağlantı ve uzak sunucu kimliği ayrı, kısa Türkçe sonuçlarla bildirilir. Ham SSH çıktısı ve özel ayarlar yayımlanmaz.
- Yükseltme SSH doğrulamasını paneli ve zamanlayıcıyı durdurmadan, kurulu dosyaları değiştirmeden tamamlar. Doğrulanmış ayarlar uygulamadan önce yeniden denetlenir ve geri alma işlemine dahil edilir.
- Salt okunur SSH kontrolü eklenir. 0.6.0 ve 0.6.1 üzerinden ayar koruyan yükseltme, tam sürümlü paket ve önceki bütün işlevler korunur.

## 0.6.1 — 2026-11-30

- Tek Netcup kurulumu; Hetzner kurulum, panel ve kuyruk başlatma işlemleri yazmadan önce engellenir.
- Tailscale ve sıkı sunucu anahtarı denetimli ortak SSH taşıması; gerçek Hetzner kimliği, kaynak ve plan parmak izi doğrulanır.
- Hetzner mail anahtarı/hesabı geçici uzak işçiyle yönetilir; merkez DNS yetkisi ayrı doğrulanır ve birincil DNS Netcup üzerinden yazılır.
- Uzak checkpoint/replay, özel hesap teslimi ve sahiplikli geri alma; kayıp SSH yanıtı yinelenen anahtar/hesap üretmez.
- Hetzner gerçek imzalayıcı/milter yetenek kanıtı; iki sunuculu merkezi sapma ve sağlık denetimi; eski yeşil uzak kart güncel kanıt olmadan korunmaz.
- ns2 60 saniye sonunda eşleşmezse mevcut ikincilde retrieve ve tam yeniden sorgu; DNS yazmaları, seri, metadata, geri alma ve eski DKIM temizliği okunarak doğrulanır.
- Arayüz sunucu bağlamı ve ayrı sunucu mail ayarları; üç alanlı mail formu korunur.
- SPEC v3, A3 yedek kapsamı ve A8 canlı inceleme sınırı belgeleri. Dal yalnız doğrulanır; yayın main + tarih etiketi sonrasında yapılır.

## 0.6.0 — 30 Kasım 2026

- Kendi sunucusu ve Mail yok JSON şablonları; otomatik sunucu/IP/Postfix/imzalayıcı tespiti ve düzenlenebilir özel ayarlar.
- Dokuz ayrı adımlı kalıcı mail kuyruğu, plan parmak izi, kilitler, kesinti sonrası devam, kontrollü geri alma ve tek seferlik hesap şifresi.
- Yıllı DKIM seçicisi, aynı yıl güvenli yenileme, idempotent yeniden uygulama, hesap sonrası imzalayıcı onarımı ve gerçek yerel ileti üzerinde imza doğrulaması.
- SPF dışındaki apex TXT koruması; uzun DKIM TXT parçalama; birincil bölge/ALSO-NOTIFY ve SOA artır → purge → notify sırası.
- Harici ve ikincil DNS için sıfır DNS yazması, tam kopyalanabilir kayıtlar ve doğrulama; alt alan adında doğru üst bölge kapsamı.
- 15 dakikalık mail sapma denetimi; eski DKIM kaydını en az yedi gün koruyan yenileme; kullanıcı kararı bekleyen alan adlarını kapsam dışında tutma.
- İki sunucuda aynı ZIP, menü ve panel; önceki 0.5.4 DNS Sync, TXT normalizasyonu, kuyruk geri bildirimi ve mevcut web/taşıma işlevleri korundu.

## 0.5.4 — 2026-11-30

- Track each manual DNS synchronization as a durable job with queued, running, completed, warning and failed outcomes. Repeated submissions reuse the active job; the worker waits for the existing maintenance and DNS locks.
- Disable the synchronization button immediately, show queue/progress feedback, refresh the report timestamp and table on completion, and surface API, worker and connection errors. Restore active-job tracking after a page reload.
- Force the explicit per-zone purge → notify → Hetzner retrieve → SOA/content verification path for manual synchronization, including already matching zones. Record completed, failed and skipped steps in the job history; preserve periodic reconciliation and external-authority exclusions.
- Publish a fresh report before the terminal job state, including failures. Detect workers that stop without recording their outcome, and expose their failure instead of leaving the button running indefinitely.
- Refuse a queued job before DNS changes if an intervening upgrade replaced its loaded engine. Guard removal with the submission and maintenance locks; an active manual job blocks removal without being stopped.
- Retain the full 0.5.3 feature inventory, menu login and settings, TXT normalization, primary-zone provisioning, reviewed no-mail application and 15-minute scheduler. Verify the suite using Python 3.8.

## 0.5.3 — 2026-11-30

- Provision only zones newly created by Netcup website creation or Site Pull restore as PowerDNS primary zones, with the verified Hetzner Tailscale peer in additive notification and AXFR metadata. Preserve existing zones, external authority exclusions and Hetzner hosting behavior.
- Check the running primary setting and peer identity before website creation. Preserve the operator's existing PowerDNS configuration; do not restart PowerDNS or mass-convert NATIVE zones during installation.
- Clear the zone cache before primary notifications; keep explicit AXFR reconciliation and independent secondary verification. A notification queue acknowledgement never means that NS2 has been verified.
- Retain the no-mail commit → purge → primary verification → notify sequence. Withhold rollback notifications if restored authoritative answers have not been verified.
- Keep the 0.5.2 timer compatibility fix, durable upgrade queue, menu login, TXT normalization, 15-minute reconciliation and complete prior feature inventory.

## 0.5.2 — 2026-11-30

- Fix false calendar-schedule rejection: systemctl's timer-array printer omits an empty TimersCalendar array even with --all. Accept absence or explicitly empty output while retaining real calendar, clock-change, wrong interval and identity checks.
- Exercise the complete upgrade against omitted-calendar output; verify that an actual calendar trigger still causes a guarded rollback.
- Observe background progress for up to five seconds in Runner, surface an observed failure directly, and print the actual ongoing phase with a status command. Record safely attributable early worker validation failures.

## 0.5.1 — 2026-11-30

- Fix the reported upgrade failure when a normal DNS reconciliation holds `dns.lock` for more than 7.5 seconds. Queue managed upgrades from a complete, verified private copy outside Runner's temporary directory.
- Wait up to 25 minutes for the maintenance and DNS locks without stopping DNS or changing the timer. Hold both descriptors through the transaction; perform live preflight only after acquiring them.
- Record queued, waiting, failed and installed/menu-pending outcomes. Prevent duplicate active submissions and preserve prepared files if the service launch acknowledgement is uncertain.
- Gate manual DNS sync with the same maintenance lock as web jobs. Keep all 0.5.0 features and upgrade rollback behavior.

## 0.5.0 — 2026-11-30

- Normalize each TXT RR's quoted chunks and DNS escapes to its actual bytes. Preserve separate records, significant spaces/case, real RDATA/TTL differences and copy counts.
- Complete persistent menu-token authentication with clean URL redirect, existing login limits, secure IP-bound cookies, and an administrator-only live-ACL Django template tag. Preserve password, token and disabled-token preference; never put the credential in the shared template or installer logs.
- Replace the 60-second DNS timer with a verified effective 15-minute schedule on both install and upgrade; preserve an intentionally stopped timer.
- Make the no-mail DNS profile executable after actual old/new policy review and explicit session-bound approval. Add private backup, stale-plan guard, scoped InnoDB transaction, SOA increment, primary verification, guarded rollback and explicit pending-secondary result.
- Upgrade the complete payload, menu integration and schedule together with rollback; retain exact versioned ZIPs. Keep all previous Quick Actions, inventory, web, SSL and transfer functions.
- Live server acceptance is not claimed by the local test results.

## 0.4.2 — DNS verification and access

- Display exact differing RRsets, TTLs, RDATA/fingerprints and copy counts; limited authoritative queries show content/TTL equality. Warning-only storage mismatch no longer sets the worker failed; confirmed authoritative content or SOA mismatch remains an error. Cool down repeated unchanged transfers.
- Both hosts labeled PROD; explicitly separate Directnic authority and local NATIVE zone.
- Add no-mail profile for plans and CSV, preserving live mail by default.
- Add local verified Tailscale listener with shared auth/job state and guarded upgrade.
- Preserve existing menu, password, DNS, transfers and Quick Actions. No permanent menu token or automatic mail record modification.

## 0.4.1 — Quick Actions dashboard

Eight quick actions and a live, searchable, combined Netcup/Hetzner domain list, with per-domain action menus and DNS filtering. Mail and WordPress are planning-only; DNS action opens synchronization status, not a record editor. Park/forward/default labels are reported only for verified managed files, otherwise the UI shows an unclassified site. URL routing accepts query strings. Existing 0.4.0 upgrades replace only the dashboard code and preserve the menu, DNS worker, authentication, configuration and job data. No separate Hetzner installation.

## 0.4.0

- Authenticated HTTPS panel on Netcup, live two-server inventory, job execution, DNS status and manual trigger, Site Pull export and new-site Netcup restore.
- Safe menu insertion, no separate Hetzner installation. Existing DNS and CLI code retained.

## 0.3.3 - Asynchronous installation and DNS difference reporting

- Remove synchronous multi-zone peer scan from installer; queue systemd worker without waiting.
- Report excluded-zone reason, record counts, RRset differences and served SOA for pending verification.
- Preserve strict verification, DNS write policy and bulk transfer.

## 0.3.2 - Netcup-only deployment

- Run the secondary worker over verified SSH stdin, without a preinstalled Hetzner application.
- Check remote NS2 identity, root and DB access; retain safe secondary locking.
- Preserve strict SSH host-key checking, existing keys, DNS eligibility rules and bulk transfer.
- Surface known SSH/peer failure reasons without dumping credentials.

## 0.3.1 - DNS inventory hotfix

- Preserve empty trailing TSV columns from MySQL (NATIVE zones have no master).
- Reject genuinely malformed inventory rows with a controlled error.
- Regression tests cover the real subprocess output path. No DNS policy or Bulk Transfer changes.

## 0.3.0 - Initial DNS worker

- Primary-driven reconciliation, strict SSH peer check, Tailscale AXFR, full stored-record fingerprint, safe NS2 creation and forced refresh, systemd timer, status and tests. Existing bulk transfer retained. No production web release.

# Changelog

## 0.2.0 - initial implementation
- Added bulk per-domain CSV validation and mixed-profile planning.
- Added Bulk Transfer using Site Pull 1.0.1 API, private persistent status and verified bundle exports.
- Added controlled fresh-site restore CLI (live acceptance pending).
- Added local Bulk Transfer interface and strict Host/Origin checks.
- Added read-only primary/secondary authoritative comparison and new-park DNS preview.
- Retained 0.1.0 planning and static web functionality.
- No production package, tag, GitHub commit, or server deployment.
