> 0.6.0 uygulama notu: Bu belge bağlayıcı v2.0 kaynak metnidir. Daha yeni kullanıcı iş emirlerinin sürüm, dal, yayın, doğrudan mail gönderimi ve mevcut alan adı kararları önceliklidir; güncel uygulama farkları SPEC-DELTA.md dosyasında tutulur.

# AGFO Domain Manager — SPEC v2.0 (bağlayıcı)

**Slug:** `agfo-domain-manager` · **Port:** 8825 · **İlk sürüm:** 1.0.0
**Depo:** `downtownck/agfo-cyberpanel` → `agfo-domain-manager/`
**Hedef:** Netcup (agfocert.net, DNS birincil) ve Hetzner (agfo.app, DNS ikincil). Tek ZIP, iki sunucuya da kurulur; kurulumda rolünü tespit eder.

> v2.0, ilk spesifikasyon ile kullanıcının bağımsız teknik değerlendirmesinin birleşimidir. Geliştirme yalnızca bu belge üzerinden yürür. Depodaki genel `SPEC.md` ile çelişirse: araç geneli kurallar (menü, tema, izsiz kaldırma, paketleme) için depo `SPEC.md`, Domain Manager'a özgü her şey için bu belge geçerlidir.

---

## 0. Geliştirici AI için çalışma kuralları

1. Önce depodaki `SPEC.md`, `README.md`, `tools/make-packages.sh`, `.github/workflows/release.yml` ve `agfo-app-store/app/installer.py` dosyalarını oku.
2. **Deponun bugünkü hali (Kasım 2026, doğrulandı):**
   - `common/` dizini **yok**. Depo `SPEC.md`'si onu hedef olarak tanımlıyor ama henüz kurulmadı.
   - `packages/` ve `packages/index.json` **yok**. `make-packages.sh` ZIP'leri `dist/<araç>-<sürüm>.zip` altına yazıyor.
   - Release, `v*` etiketi push edilince (`release.yml`) **bütün araçların** ZIP'leriyle çıkıyor; etiketler tarih tabanlı (`v2026.10.28` gibi).
   - Var olmayan bir bileşeni varmış gibi kullanma. Domain Manager'ın ihtiyaç duyduğu ortak kodu §12'deki "Adım 0" ile sen kurarsın.
3. **Yayın:** kodu doğrudan `main`'e push et, ardından tarih tabanlı etiketi (`vYYYY.MM.DD`, aynı gün ikinciyse `vYYYY.MM.DD.2`) sen push et. Kullanıcı PR birleştirmez. Yayından sonra kullanıcıya Domain Manager ZIP'inin doğrudan indirme bağlantısını ver.
4. Paket adı `agfo-domain-manager-1.0.0.zip`; ad sonuna ek yok. Ön yayın/deneme ortamı için İngilizce terimi hiçbir yerde kullanma, "test" de.
5. Yalnızca Python standart kütüphanesi, en düşük **Python 3.8** (`match`, `tomllib`, `X | None` yok).
6. **Public depoya sunucu IP adresi, gerçek site Linux kullanıcı adı, jeton, şifre yazılmaz.** Bu belgede IP'ler `<NETCUP_IP>`, `<HETZNER_IP>`, `<NETCUP_TS_IP>`, `<HETZNER_TS_IP>` (Tailscale) yer tutucularıyla geçer; gerçek değerler sunucuda `/opt/agfo-domain-manager/config/servers.json` içinde (ZIP'e girmez, depoya girmez).
7. CyberPanel ve PowerDNS komutlarını **kurulu sürümde doğrula** (`cyberpanel --help`, `/usr/local/CyberCP` kaynakları, `pdns_server --version`, `/etc/pdns/pdns.conf`). Bu belgedeki komut adları rehberdir.
8. Hiçbir işlevin "çalıştı" sayılması için yalnızca komutun dönüş kodu yeterli değildir; sonuç her zaman ayrıca okunarak doğrulanır (§11.1).

---

## 1. Amaç ve öncelik

İlk ihtiyaç: **11 alan adını topluca park etmek** ve bunu iki sunuculu DNS yapısıyla doğru yönetmek. 1.0.0 bu ihtiyacı uçtan uca çözmek zorundadır.

Genel kapsam: alan adı ekleme (tek/toplu), park, alias, yönlendirme, varsayılan sayfa, silme, SSL, iki sunuculu DNS, mail profilleri, WordPress, envanter ve bitiş takibi, sağlık denetimi ve kurtarma. Sunucular arası hosting taşıma ilk sürümlerde yok (§10, 1.5.0).

---

## 2. Sunucu ve DNS mimarisi (çekirdek)

Hosting sunucusu ile DNS otoritesi birbirinden bağımsızdır.

| | Netcup | Hetzner |
|---|---|---|
| Alan adı | agfocert.net | agfo.app |
| Hosting | evet | evet |
| DNS rolü | **Birincil** — ns1.agfocert.net | **İkincil** — ns2.agfocert.net |
| Bölge kaynağı | PowerDNS (CyberPanel), yazılabilir | PowerDNS ikincil, salt okunur, AXFR ile alır |
| Bağlantı | Tailscale | Tailscale |

- Bir alan adının sitesi hangi sunucuda olursa olsun, AGFO DNS'i kullanıyorsa **bölge her zaman Netcup'ta birincil, Hetzner'da ikincil** olur.
- İki sunucunun haberleşmesi isteğe bağlı değil, DNS yönetiminin temel parçasıdır.
- Her sunucudaki Domain Manager örneği kendi rolünü bilir (`servers.json` → `role: primary_dns | secondary_dns`, `hosting: true`).

### 2.1 Sunucular arası iletişim

- Yalnızca Tailscale adresleri üzerinden (`<NETCUP_TS_IP>` ↔ `<HETZNER_TS_IP>`), port 8825, HTTPS.
- Kimlik doğrulama: paylaşılan anahtarla HMAC-SHA256 imzalı istek (zaman damgası ± 60 sn, nonce tekrar koruması). Anahtar kurulumda bir tarafta üretilir, diğer tarafa ortam değişkeniyle verilir (`AGFO_DM_PEER_KEY`).
- Karşı uçtan gelen istek yalnızca `peer_allow_ips` listesindeki Tailscale IP'sinden kabul edilir.
- Uzak işlem uçları dar tutulur: `zone.create_secondary`, `zone.delete_secondary`, `zone.retrieve`, `zone.soa`, `site.create`, `site.inventory`, `health`. Genel komut çalıştırma ucu yok.
- Karşı sunucuya ulaşılamazsa iş durur, "eş sunucuya ulaşılamadı" adımıyla bekler; yarım bölge bırakılmaz (§6).

### 2.2 Hetzner'da yeni alan adı oluşturma akışı (örnek, otomatik)

1. Hetzner'da hosting oluştur (CyberPanel).
2. Netcup'ta birincil bölgeyi oluştur.
3. A (ve varsa AAAA) kaydını `<HETZNER_IP>`'ye yönlendir; www kaydı.
4. Netcup'ta bölge için AXFR iznini ve NOTIFY hedefini tanımla (Hetzner'ın Tailscale/genel IP'si; PowerDNS'te `ALLOW-AXFR-FROM` meta verisi ve `also-notify`).
5. Hetzner'da ikincil bölgeyi oluştur (birincil: Netcup).
6. İlk transferi tetikle (`pdns_control retrieve <bölge>`), SOA seri numaralarını karşılaştır.
7. İki yetkili sunucuya doğrudan sor (`ns1`, `ns2`); A, NS, SOA, MX yanıtları birebir aynı olmalı.
8. Kullanıcıya kayıt firmasında yapılacak NS değişikliğini göster (ns1/ns2.agfocert.net). Firma API adaptörü varsa onaylı uygula.
9. Yayılımı izle; alan adı bu sunucuyu gösterdiğinde SSL al.

Netcup'ta oluşturulan alan adı için aynı akış, adım 1'de hosting Netcup'ta olacak şekilde çalışır.

### 2.3 DNS modları (alan adı başına)

| Mod | Davranış |
|---|---|
| **AGFO DNS** | ns1/ns2.agfocert.net; birincil + ikincil akışı (§2.2) |
| **Harici DNS** | Kayıtlar başka sağlayıcıda (Directnic, GoDaddy, Cloudflare…). Adaptör varsa API ile, yoksa "elle yapılacaklar" tablosu + doğrulama |
| **Dokunma** | Yalnızca hosting; DNS'e hiçbir işlem yapılmaz |

### 2.4 Bilinen tuzaklar (yaşanmış, kural)

- **PowerDNS ikincil bölgesi ilk transferden önce REFUSED döner.** İkincil oluşturuldu diye başarı raporlanmaz; `retrieve` tetiklenir, SOA eşleşene kadar (zaman aşımı ile) yoklanır. REFUSED sürerse AXFR izni, NOTIFY ve Hetzner'ın `pdns.conf` ikincil ayarı (`secondary=yes`, sürüme göre eski adı `slave=yes`) denetlenir ve tanı adımı olarak gösterilir.
- **SOA seri numarası** birincilde her değişiklikte artmalı; artmıyorsa ikincil eski kalır. Her DNS yazımından sonra seri artışı ve ikincil eşleşmesi doğrulanır.
- **Glue:** ns1/ns2.agfocert.net glue kayıtları agfocert.net'in kayıt firmasında (Güzel). Güzel iptal edilecek; portföy ekranı bunu kritik bağımlılık olarak gösterir (§3.11).
- ns2 Hetzner'dan kalkarsa yedek plan Hurricane Electric ücretsiz ikincil DNS'tir; adaptör arayüzü bunu ileride ekleyebilecek biçimde tasarlanır, 1.x'te zorunlu değil.

---

## 3. Özellikler

### 3.1 Envanter

Sütunlar: Alan adı · Tür (site / alt alan adı / alias / park / yönlendirme) · Sunucu (Netcup/Hetzner) · DNS modu · Birincil/ikincil eşleşme (SOA) · PHP · SSL bitişi · Mail profili · Kayıt firması · Kayıt bitişi · Durum.

- Kaynak: iki sunucunun CyberPanel listeleri + PowerDNS bölgeleri (eş sunucudan `site.inventory`). Tek ekranda iki sunucu.
- Filtre, arama, CSV dışa aktarma; satıra tıklayınca detay.

### 3.2 Ekleme — tekli

| Alan | Seçenekler |
|---|---|
| Alan adı | metin (IDN → punycode, sıkı doğrulama) |
| Sunucu | Netcup · Hetzner |
| Tür | Site · Alt alan adı · Alias · Park · Yönlendirme |
| PHP | o sunucuda kurulu lsphp sürümleri |
| Başlangıç sayfası | Boş · Varsayılan · Park · WordPress (1.2.0) |
| www | www + yönlendirme yönü (www→çıplak veya tersi) |
| DNS modu | AGFO DNS · Harici · Dokunma |
| Mail profili | §3.8 |
| SSL | Açık |

Akış: **Plan göster** → onay → kuyruk. Plan; her adımı, dokunulacak her dosyayı/kaydı ve eş sunucuda yapılacakları listeler.

**Var olan siteye asla üzerine yazılmaz.** Alan adı herhangi bir sunucuda site, alt alan adı, alias veya DNS bölgesi olarak zaten varsa plan bunu gösterir ve satır "zaten var" olarak durur; kullanıcı ancak açıkça "mevcut bölgeyi koru, yalnızca eksikleri ekle" seçerse devam edilir.

**www ve çıplak alan adı ayrımı:** her eklemede iki ad da ele alınır: ikisi için DNS kaydı, ikisini kapsayan SSL, seçilen yöne tek bir kalıcı yönlendirme. SSL yalnızca DNS'i bu sunucuyu gösteren adlar için istenir; www çözülmüyorsa yalnız çıplak adla alınır, www sonradan eklenir.

### 3.3 Toplu ekleme (1.0.0'da)

- Girdi: metin kutusu (satır başına alan adı + formdan ortak ayarlar) veya CSV.
- CSV: `domain,server,type,parent,target,php,start_page,www,dns_mode,mail_profile,ssl`
- Örnek CSV indirme düğmesi. Hazır **"Park"** profiliyle 11 alan adı tek seferde: Park sayfası + AGFO DNS + "Mail yok" profili + SSL.
- Plan tablosu satır satır doğrular; hatalı satırlar işaretlenir, yalnızca geçerliler çalıştırılabilir.
- Sıralı yürütme. **Her alan adından sonra sağlık denetimi:** CyberPanel paneli (`lscpd`, 8090) ve OLS ayakta mı, PowerDNS yanıt veriyor mu. Değilse kuyruk durur, kalan satırlar "çalıştırılmadı" olur. (Altı uygulamanın art arda kurulması paneli bozmuştu.)
- Sonuç CSV'si; tek seferlik şifreler yalnızca burada ve ekranda bir kez.

### 3.4 Park ve alias

- **Park:** hafif site + park sayfası şablonu; varsayılan mail profili "Mail yok".
- **Alias:** mevcut sitenin aliası (aynı içerik).
- Park → site dönüştürme.

### 3.5 Yönlendirme

- 301/302, yolu koru, sorgu dizgesini koru, www dahil; alt yol kuralları tablosu.
- Uygulama: sitenin `.htaccess` dosyasında işaretli blok (`# agfo-dm:redirect:start` … `:end`); kaldırırken yalnızca blok çıkar. Vhost'a dokunmak gerekirse aynı işaretli blok kuralı ve snapshot (§3.12).
- Yönlendirme hedefi URL olarak ayrıştırılıp doğrulanır; `.htaccess`'e kaçışsız girdi yazılmaz.

### 3.6 Varsayılan sayfa

- Açık temalı şablonlar: Yapım aşamasında · Park · Kurumsal kartvizit. Değişkenler: `{{domain}} {{company}} {{phone}} {{email}} {{address}} {{year}}`. Bağlantılar altı çizili değil.
- Özel HTML şablon yüklenebilir.
- Var olan `index.*` dosyası üzerine yazılmaz: sayfa yalnızca docroot boşsa veya yalnızca CyberPanel'in varsayılan sayfası varsa konur; aksi halde plan durur ve sorar. CyberPanel'in varsayılan "CyberPanel Installed" sayfası denetimde uyarı verir (paneli dışarıya duyurur).

### 3.7 Silme (güvenli varsayılanlar)

| İşlem | Varsayılan |
|---|---|
| Siteyi pasifleştir (bakım sayfası / vhost devre dışı) | **Açık** |
| Dosyaları arşivle | **Açık** |
| Dosyaları kalıcı sil | Kapalı |
| Veritabanını sil | Kapalı |
| Mail kutularını sil | Kapalı |
| DNS bölgesini sil (birincil + ikincil) | Kapalı |
| SSL sertifikasını sil | Kapalı |

- **`deleteWebsite`'ın gerçekte neyi birlikte sildiği kurulu sürümde doğrulanmalı** (dosyalar, DB, mail, DNS, SSL). Komut birden fazla bileşeni birlikte siliyorsa arayüz bağımsız onay kutusu göstermez; o bileşenler tek "Kalıcı sil" seçeneğinde birleşir ve uyarı açıkça hangi bileşenlerin gideceğini yazar. Doğrulama sonucu `docs/cyberpanel-delete-matrix.md` içine yazılır.
- Kalıcı silmeden önce otomatik yedek (site arşivi + DB dökümü), saklama süresi ayarlanabilir (varsayılan 30 gün).
- Onay: alan adı elle yazılmadan Sil düğmesi pasif; toplu silmede "SİL" yazma.
- **Korumalı liste otomatik oluşur** ve elle genişletilir: sunucu hostname'leri, panel erişim adresleri, DNS hizmet adları (agfocert.net, ns1/ns2.agfocert.net), AGFO araçlarının `public_url` alan adları, ayrıca kullanıcının işaretlediği kritik siteler. Korumalı alan adı silinemez; DNS'i ve mail kayıtları yalnızca ayrı bir "korumayı geçici kaldır" onayıyla değiştirilebilir.

### 3.8 Mail profilleri

| Profil | Davranış |
|---|---|
| **Mail yok** | Null MX (`MX 0 .`, RFC 7505), `v=spf1 -all`, `v=DMARC1; p=reject`. Park edilen alan adlarında varsayılan; sahte gönderimi zorlaştırır |
| **Yerel mail** | Postfix + Dovecot (CyberPanel), DKIM sunucuda üretilir |
| **Purelymail** | Sağlayıcının MX/SPF/DKIM/DMARC kayıtları (şablon) |
| **Microsoft 365** | Sağlayıcının kayıtları (MX, autodiscover, selector1/2 DKIM CNAME, SPF, doğrulama TXT) |
| **Google Workspace** | Sağlayıcının kayıtları |
| **Harici mail** | Mevcut kayıtlar okunur ve olduğu gibi korunur, hiç değiştirilmez |
| **Özel** | Kullanıcı tanımlı kayıt kümesi |

- **Profil koda gömülmez, DNS'ten tespit edilir.** Bir alan adının mevcut profili MX/SPF/DKIM kayıtları okunarak önerilir (ör. MX `*.mail.protection.outlook.com` → Microsoft 365, Purelymail MX → Purelymail); kullanıcı onaylar. Hiçbir alan adı için "şu sağlayıcıyı kullanıyor" varsayımı sabit yazılmaz.
- Profil değişikliği önce eski → yeni kayıt farkını gösterir.
- Mail kutusu yönetimi, yönlendirme, catch-all: 1.1.0.

### 3.9 DNS kayıt yönetimi

- AGFO DNS bölgelerinde kayıt listeleme/ekleme/düzenleme/silme (A, AAAA, CNAME, MX, TXT, SRV, CAA, NS), TTL. Yazma yalnızca birincilde; her yazımdan sonra SOA artışı + ikincil eşleşmesi doğrulanır.
- Her değişiklik önce fark gösterir ve onay ister. Bölge silme alan adı yazılarak onaylanır.
- Şablonlar: "Web + mail profili", "Yalnızca web", "Park (Mail yok)". BIND biçiminde içe/dışa aktarma.
- **DNS içe al:** harici DNS'teki mevcut kayıtlar DoH ile okunup yeni bölgeyle karşılaştırılır; NS değişikliğinden önce mail kayıtları birebir hazır değilse NS adımına geçilmez.

### 3.10 Sağlık denetimi ve yayılım izleyici

- **Delegasyon:** TLD sunucularındaki NS + glue.
- **Yetkili sunucular:** ns1 ve ns2'ye doğrudan sorgu; SOA ve kayıt eşleşmesi.
- **Çözümleyiciler:** Google ve Cloudflare DoH (`dns.google/resolve`, `cloudflare-dns.com/dns-query`) ve ayarlanabilir ek çözümleyiciler; ayrı ayrı gösterilir. Durum: Başlamadı / Yayılıyor / Tamamlandı / SORUN VAR. Mail kayıtları yanlışsa "POSTA RİSKİ" + bildirim.
- **Web/SSL:** HTTP durumu, yönlendirme zinciri, SSL geçerliliği ve bitişi; önbellek için `?agfo-check=<rastgele>`; sitelere eklenen `X-AGFO-Server: netcup|hetzner` başlığı ile cevabın hangi sunucudan geldiği.
- **Uyarılar:** AAAA eski IP'de kalmış (IPv6 ziyaretçiler eski yere gider); NS'lerin hepsi aynı IP'de; CAA yok (`0 issue "letsencrypt.org"` önerisi); işlevsiz `_domainkey` TXT; birden fazla SPF; DMARC yok; "CyberPanel Installed" sayfası.
- Kayıt firması "kaydedildi" dese bile sonuç çözümleyiciden okunur (Directnic NS formu isteği sessizce reddetmişti).
- Günlük zamanlayıcı + elle "Denetle".

### 3.11 Portföy (1.3.0)

Alan adı başına: kayıt firması, kayıt/yenileme tarihi (RDAP, `https://rdap.org/domain/<ad>`), otomatik yenileme durumu, yıllık maliyet, kullanım amacı, glue kaydının yeri, mail sağlayıcısı, "kullanılmıyor" işareti.
- **Sağlayıcı bağımlılık raporu:** bir sağlayıcı seçilir (ör. Güzel); kayıt / NS / DNS kaydı / mail / glue türünden bağlı her alan adı listelenir. CSV.
- Bitiş uyarıları: 30/14/7 gün.

### 3.12 Snapshot ve geri dönüş

- Her değişiklikten önce alan adı snapshot'ı: DNS bölgesi (birincil), vhost yapılandırması, `.htaccess` AGFO blokları, SSL meta verisi, Domain Manager kaydı. `/var/lib/agfo/domain-manager/snapshots/<alan>/<zaman>.json`.
- İki snapshot arasında fark görüntüleme; seçilen snapshot'a kontrollü geri dönüş (önce plan + fark).
- Geri alma (rollback) bu snapshot'ları kullanır.

### 3.13 Yapılandırma sapması (drift) tespiti

CyberPanel'den veya elle yapılan değişiklikleri bulur: Domain Manager kaydı + son snapshot ile gerçek durum (CyberPanel listesi, PowerDNS, vhost, `.htaccess`, SSL) karşılaştırılır. Farklar listelenir; kullanıcı "gerçek durumu benimse" veya "kayıtlı duruma dön (plan)" seçer. Günlük çalışır. 1.0.0'da salt okunur liste, 1.3.0'da eylemler.

### 3.14 Domain Rescue (1.3.0)

Erişilemeyen alan adı için teşhis sihirbazı: DNS (delegasyon, yetkili yanıt, A/AAAA) → SSL (geçerlilik, ad uyumu) → yönlendirme döngüsü → vhost/OLS → WordPress (siteurl/home, ölümcül hata, bakım dosyası). Her bulgu için önerilen düzeltme; uygulama onaylı ve snapshot'lı.

### 3.15 Güncelleme yöneticisi

GitHub Releases'ten yeni sürüm kontrolü, CHANGELOG gösterimi, ZIP SHA-256 doğrulaması, güncelleme öncesi yapılandırma yedeği, önceki sürüme dönüş. **Her güncelleme kullanıcı onayına bağlı**; otomatik kurulum yok. Kurulumu `install.sh` yapar (idempotent, ayar koruyan).

---

## 4. Mimari

```
agfo-domain-manager/
├── VERSION  install.sh  uninstall.sh  README.md  CHANGELOG.md  SPEC.md
├── app/
│   ├── server.py  api.py  jobs.py  plan.py
│   ├── adapters/
│   │   ├── cyberpanel.py      → common/agfo_cyberpanel.py üzerinde ince katman
│   │   ├── ols.py             vhost/.htaccess işaretli bloklar
│   │   ├── powerdns.py        bölge/kayıt, SOA, retrieve, meta veri
│   │   ├── wordpress.py
│   │   ├── mail.py            profiller, tespit, kayıt şablonları
│   │   └── registrars/        base.py, cloudflare.py, directnic.py, godaddy.py
│   ├── cluster/
│   │   ├── server_registry.py servers.json, roller, eş sağlığı
│   │   ├── peer.py            HMAC imzalı Tailscale istemci/sunucu
│   │   ├── primary_dns.py     Netcup tarafı: bölge, AXFR izni, NOTIFY
│   │   ├── secondary_dns.py   Hetzner tarafı: ikincil bölge, retrieve
│   │   └── synchronization.py SOA karşılaştırma, envanter birleştirme
│   ├── checks/                dns.py (stdlib UDP istemci + DoH), web.py, mail.py, rdap.py
│   ├── recovery/
│   │   ├── snapshots.py
│   │   └── rollback.py
│   ├── templates/
│   └── ui/                    vanilla JS, common/ui/agfo-light.css
├── config/  config.example.json  servers.example.json
├── systemd/ agfo-domain-manager.service, -check.timer, -certwatch.timer
├── docs/    cyberpanel-delete-matrix.md, cyberpanel-commands.md
└── tests/   birim + entegrasyon (§11)
```

- Veri: `/opt/agfo-domain-manager/data/dm.sqlite` (domains, jobs, job_steps, locks, snapshots, audit, checks, settings). WAL modu.
- Bütün kabuk çağrıları `subprocess.run([...], shell=False)`; girdi asla kabuk/SQL/`.htaccess` dizgesine kaçışsız eklenmez.

---

## 5. Arayüz

- Açık tema (`common/ui/agfo-light.css`), WCAG AA, koyu zeminde koyu metin yok, bağlantılar altı çizili değil.
- Sekmeler: Alan Adları · Ekle · Toplu · DNS · Denetim · İşler · Portföy · Ayarlar.
- Kısa, net etiketler ve düğmeler; açıklama paragrafı yok. Türkçe (`ui/i18n/tr.json`).

---

## 6. İş kuyruğu, kilit ve kurtarma (ZORUNLU)

- **Alan adı kilidi:** aynı alan adı için aynı anda iki iş çalışamaz (SQLite `locks` tablosu, iki sunucu arasında birincil DNS sunucusu kilidin sahibidir). Kilit, iş bitince veya iş "terk edildi" işaretlenince bırakılır.
- **Adım idempotansı ve devam:** her adım (`job_steps`) başlamadan `running`, bitince `done` + sonuç yazar. Servis/sunucu yeniden başlarsa `done` adımlar tekrar çalışmaz; `running` kalan adım önce "gerçekte olmuş mu" denetimiyle doğrulanır (ör. site dizini var mı, bölge var mı), sonra ya `done` işaretlenir ya yeniden çalışır.
- **Plan geçerliliği:** onaylanan plan, oluşturulduğu andaki durumun parmak izini (ilgili site/bölge/kayıtların özeti) taşır. Yürütme başında parmak izi yeniden hesaplanır; farklıysa onay geçersizdir, yeni plan gösterilir.
- **Geri alma:** her adımın tanımlı bir ters adımı vardır; geri alma snapshot ve adım kayıtlarıyla yapılır. Geri almanın gerçekten çalıştığı testlerle kanıtlanır (§11).
- Kesintide kullanıcıya: "Devam et", "Geri al", "Terk et (elle düzelteceğim)".

---

## 7. Güvenlik

Gereksiz karmaşıklık eklemeden:
- Standart AGFO tabanı: PBKDF2-SHA256 şifre, IP başına kaba kuvvet kilidi, HttpOnly + SameSite=Strict çerez, CSRF başlığı, Origin denetimi, `allow_ips`, menüden giriş jetonu.
- API jetonları kapsamlı (`read`, `write`, `delete`), iptal edilebilir.
- Sunucular arası erişim yalnızca Tailscale IP'si + HMAC (§2.1).
- Alan adı, URL ve komut argümanları beyaz liste doğrulamasından geçer.
- Dosya işlemlerinde sembolik bağlantı denetimi: hedef yol `realpath` ile site kökünün içinde olmalı; dışarı çıkan bağlantı izlenmez.
- Şifre ve jetonlar loglara, iş kayıtlarına, hata mesajlarına sızmaz (`mask_argv`, `redact`). DB şifreleri sunucuda üretilip doğrudan dosyaya yazılır.
- `config.json` ve `servers.json`: root, 600.

---

## 8. Kurulum, menü, kaldırma, paketleme (ZORUNLU)

Depo `SPEC.md`'sindeki genel kurallar aynen geçerli; Domain Manager'a özgü noktalar:

- Package Runner ile, tty'siz, soru sormadan; parametre almaz. Hata ve tanı çıktısı **stdout'a** (Runner stderr'i göstermiyor). Ortam değişkenleri: `AGFO_DM_ADMIN_PASS`, `AGFO_DM_PORT` (8825), `AGFO_DM_ALLOW_IPS`, `AGFO_DM_PUBLIC_URL`, `AGFO_DM_ROLE=primary_dns|secondary_dns`, `AGFO_DM_PEER_URL`, `AGFO_DM_PEER_KEY`, `AGFO_SERVER=netcup|hetzner`.
- Runner çalışma dizininden `/opt/agfo-domain-manager/` altına kopyalayıp oradan çalıştır.
- Idempotent, ayar koruyan yeniden kurulum.
- Port 8825 boş mu denetlenir. (Depo `SPEC.md` açık sorular bölümünde 8825'in bir sonraki araca ayrılması soruluyor; bu araç onu alır ve tabloya aynı commit'te işlenir.)
- **Hetzner:** kurulum sonunda "Hetzner Console → Firewall → Inbound: TCP 8825 ekleyin" (Tailscale dışından erişim istenmiyorsa gerekmez, bunu da yaz). PHP 8.4 ve lsphp sürümlerine dokunulmaz.
- **Netcup:** port firewalld/ufw ile açılır, manifeste `via` yazılır; AGFO SafeGuard'a bağımlılık yok.
- Menü: `/var/lib/agfo/menu.d/agfo-domain-manager.json` + `agfo-menu sync`. `agfo-menu` henüz `common/`da yoksa depo `SPEC.md`'sindeki tasarıma göre Adım 0'da kurulur; o da yoksa geçici olarak mevcut `agfo-ssh-menu` kalıbıyla, yalnızca kendi işaretli bloğunu ekleyip silerek.
- İzsiz kaldırma manifeste göre. **CyberPanel'e ait siteler, bölgeler, mail kutuları, DB'ler silinmez.** Snapshot ve yedekler yalnızca `AGFO_DM_PURGE_DATA=1` ile silinir. Sitelerdeki AGFO `.htaccess` blokları kalır (kaldırma çıktısında belirtilir).
- Paketleme: mevcut `make-packages.sh` (`dist/`) kullanılır; `common/` her ZIP'e kopyalanacak şekilde betik genişletilir. `packages/` + `index.json` geçişi depo genelinde ayrı bir iştir, bu aracın 1.0.0'ını bekletmez.

---

## 9. Taşımalardan öğrenilenler (kural olarak)

agfocert.com, agfocert.es ve panlectic.info'nun netcup'a taşınmasında yaşananlar:

1. **CyberPanel CLI her durumda 0 ile çıkar**; sonuç son JSON satırında, asıl ölçüt `errorMessage`. `createDatabase`, `issueSSL`, `deleteWebsite` hatada da `success:1` basabilir. SSL sonucu `SSL_RESULT=` satırında. Her komuttan sonra sonuç ayrıca doğrulanır (site dizini oluştu mu, bölge var mı).
2. **Site Linux kullanıcısı alan adından tahmin edilemez**; site dizininin sahibinden okunur.
3. **MySQL bağlantısı:** `--no-defaults` ile çalıştırılan istemci bağlantı sorunu yaşattı. Bağlantı bilgisi her zaman açıkça verilen geçici defaults dosyasıyla (600, iş sonunda silinir) sağlanır; şifre komut satırına yazılmaz. Davranış kurulumda bir bağlantı testiyle sınanır.
4. **Veritabanı dökümü** bir view tablosunda yarıda kesildi: `--single-transaction --routines --triggers`; view/DEFINER hatasında view'lar ayrı dökülür, DEFINER temizlenir.
5. **PowerDNS ikincil REFUSED**, **AXFR ve SOA doğrulaması** (§2.4).
6. **SSL DNS'e bağlıdır:** CyberPanel SSL'i ancak ad bu sunucuyu gösterince alır; SSL kopyalanamaz (güvenlik denetimine takıldı). DNS hazır değilse SSL "beklemede", günlük denetim çözülünce dener.
7. **www ve çıplak ad ayrı ele alınır** (§3.2).
8. **Mevcut sitelerin üzerine yazılmaz** (§3.2, §3.6).
9. **Web taşınırken mail korunur:** mail kayıtları NS değişmeden önce yeni DNS'te birebir hazır; dış hesaptan test maili ile doğrulanmadan "Tamamlandı" denmez. agfocert.es'te mail ayrı sağlayıcıda kaldı → "Harici mail" profili.
10. **TTL önceden düşürülür; eski DNS'teki A kaydı da yeni sunucuya çevrilir** ki NS geçişi sırasında iki taraf aynı cevabı versin.
11. **netcup giden 25 kapalı**, Gmail netcup IP'sinden doğrudan gönderimi reddediyor; giden mail relay (SMTP2GO) ile. WordPress'in varsayılan `wp_mail`'i yerel sendmail kullanır → SPF softfail. WP kurulumunda SMTP yoksa uyarı. Göndermeyen IP SPF'e eklenmez.
12. **WP komutları site kullanıcısıyla ve sitenin lsphp'siyle**, `HTTP_HOST` ayarlı.
13. **Elle dosya taşıtma yok;** sunucular arası iş çekme modeliyle, Tailscale üzerinden, tek çalıştırmada.
14. **Canlı sitede test hesabı açılmaz.**
15. **Geçici erişim ve dosyalar** (SSH anahtarı, döküm, indirme) iş bitince silinir, logda "temizlendi" satırı olur.
16. **Hazırlık ile değişiklik ayrı:** önce plan ve kuru çalıştırma, değişiklik en sonda.

### 9.1 Depodaki hazır kod

`agfo-app-store/app/installer.py` içindeki `CyberPanel` sınıfı (`cli`, `parse_result`, `run_checked`, `create_website`, `create_database`, `change_php`, `delete_*`, `issue_ssl`, `site_user`), `php_binary`, `site_php_version`, `demote_spec`, `fix_permissions`, `dump_database`, `_mysql_defaults_file`, `rollback`, `mask_argv`, `redact`, `probe_url` → `common/agfo_cyberpanel.py`'ye taşınır. App Store bu modüle bağlanır ve hiçbir işlevini kaybetmez (App Store MINOR sürüm). Taşımalardaki diğer komutlar terminalde tek seferlik çalıştırıldı; depoda ayrı taşıma betiği yok.

---

## 10. Sürüm planı

| Sürüm | İçerik |
|---|---|
| **1.0.0** | Envanter (iki sunucu), tekli ve **toplu** ekleme, park, alias, **yönlendirme**, varsayılan sayfa, **iki sunuculu DNS** (birincil/ikincil, AXFR, SOA, yetkili yanıt doğrulama), www/çıplak, SSL ("beklemede" akışı), "Mail yok" profili + profil tespiti (salt okunur), güvenli silme, otomatik korumalı liste, iş kuyruğu/kilit/devam/plan geçerliliği, snapshot + rollback, drift listesi (salt okunur), temel sağlık denetimi |
| 1.1.0 | Mail profillerinin tamamı (yerel, Purelymail, M365, Google, harici, özel), mail kutuları, DKIM/SPF/DMARC yönetimi, mail yönlendirme |
| 1.2.0 | WordPress (SMTP uyarısıyla), PHP sürümü (tekli/toplu), FTP, veritabanı yönetimi |
| 1.3.0 | RDAP + portföy + sağlayıcı bağımlılık raporu, bildirimler (SMTP/webhook), gelişmiş yayılım izleyici, Domain Rescue, drift eylemleri |
| 1.4.0 | Harici DNS/kayıt firması adaptörleri (Cloudflare, Directnic, GoDaddy), DNS içe al ve NS geçiş asistanı |
| 1.5.0 | JSON API, `agfo-domain` CLI, güncelleme yöneticisi, sunucular arası hosting taşıma (WordPress için mevcut AGFO Site Pull altyapısı) |

Her sürüm kendi başına kurulabilir, öncekinin hiçbir işlevini kaybetmez.

---

## 11. Testler ve kabul

### 11.1 Doğrulama ilkesi
Her yazma işleminden sonra sonuç okunarak doğrulanır; dönüş kodu tek başına başarı sayılmaz.

### 11.2 Otomatik testler (`tests/`)
- Birim: alan adı/URL doğrulama, CSV ayrıştırma, `parse_result` örnek çıktıları (başarı, `success:1` + hata mesajı, JSON yok), plan parmak izi, HMAC imza/tekrar koruması, symlink denetimi, log maskeleme.
- Entegrasyon (test VM'de, sahte CyberPanel/PowerDNS veya gerçek kurulum): adım devamı (yarıda öldürülen servis → yeniden başlat → `done` adımlar tekrarlanmıyor), alan adı kilidi, plan geçersizleşmesi, **rollback'in gerçekten önceki duruma döndürdüğü** (snapshot karşılaştırmasıyla).

### 11.3 Kabul (sıra: test VM → Netcup → Hetzner)
1. Temiz kurulum iki sunucuda: servis, port, menü, açık tema, eşler birbirini görüyor.
2. Yeniden kurulum: ayarlar, anahtarlar, korumalı liste, iş geçmişi korunmuş; menü girdisi tek.
3. **11 alan adı toplu park (Park profili):** her biri için Netcup birincil + Hetzner ikincil bölge, SOA eşit, ns1/ns2 aynı yanıt, Null MX + SPF -all + DMARC reject, park sayfası; DNS'i yönlenen alan adlarında SSL; diğerleri "beklemede".
4. Hetzner'da site oluşturma: §2.2'nin dokuz adımı; ilk anda REFUSED dönen ikincil, retrieve sonrası eşleşiyor.
5. Var olan bir alan adını ekleme denemesi: plan "zaten var" diye duruyor, hiçbir şey değişmiyor.
6. Yönlendirme (301, yol korumalı) ve kaldırılması; `.htaccess`'te başka satır değişmemiş.
7. Silme: varsayılanlarla yalnızca pasifleştirme + arşiv; korumalı alan adı silinemiyor; kalıcı silme matrisi doğrulanmış.
8. Toplu işin ortasında servis yeniden başlatılıyor: iş kaldığı yerden devam ediyor.
9. Panel bozulma simülasyonu: toplu iş duruyor, kalan satırlar "çalıştırılmadı".
10. Drift: CyberPanel'den elle eklenen kayıt listede görünüyor.
11. Tam kaldırma: `agfo-trace-check` temiz, siteler ve bölgeler yerinde, diğer araçların menüsü sağlam.
12. `python3.8 -m py_compile` ve `bash -n` temiz.

---

## 12. Uygulama sırası

**Adım 0 — Ortak altyapı (ayrı commit):** `common/agfo_cyberpanel.py` (App Store'dan taşıma + App Store'un bağlanması), `common/agfo_common.py` (sunucu tespiti, manifest, port), `common/ui/agfo-light.css`, `make-packages.sh`'ın `common/`u ZIP'lere kopyalaması. Mevcut araçların davranışı değişmez.
**Adım 1 —** `cluster/` + `adapters/powerdns.py`: iki sunucu arasında bölge oluştur/sil/retrieve/SOA; kabul testi 4.
**Adım 2 —** iş kuyruğu, kilit, snapshot, rollback; testler.
**Adım 3 —** ekleme (tekli + toplu), park, alias, yönlendirme, varsayılan sayfa, SSL, Mail yok profili.
**Adım 4 —** silme, korumalı liste, drift listesi, sağlık denetimi, arayüz.
**Adım 5 —** kurulum/kaldırma/menü, kabul testleri, `vYYYY.MM.DD` etiketi, indirme bağlantısı.

## 13. Teslimde kullanıcıya verilecekler

- Domain Manager ZIP'inin doğrudan indirme bağlantısı
- Netcup ve Hetzner için ayrı kurulum komutları ve ortam değişkenleri (önce Netcup)
- Eş anahtarının iki tarafa nasıl verileceği
- Hetzner Console port notu
- Kaldırma komutu ve modları
- `docs/cyberpanel-delete-matrix.md` özeti
- CHANGELOG
