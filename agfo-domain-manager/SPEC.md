# AGFO Domain Manager — SPEC v3.0 (bağlayıcı)

**Tarih:** 30 Kasım 2026 · **Kurulu sürüm:** 0.5.3 (Netcup) · **Hedef:** 1.0.0
**Depo:** `downtownck/agfo-cyberpanel` → `agfo-domain-manager/` · **Port:** 8825 (HTTPS)

Bu belge SPEC v2.0'ın yerini alır. v2.0 tasarım hedefiydi; v3.0 ise kurulu 0.5.3'ün gerçek mimarisini esas alır, v2.0'dan kalan işleri sürümlere böler ve yaşanan olaylardan çıkan kuralları ekler. Araç geneli kurallar (menü, tema, paketleme, izsiz kaldırma) için depodaki `SPEC.md` geçerlidir. Domain Manager'a özgü her konuda bu belge geçerlidir. `SPEC-DELTA.md` sürüm notu olarak kalır, bağlayıcı değildir.

---

## 0. Geliştirici için kurallar

1. Yalnızca Python standart kütüphanesi, en düşük Python 3.8. `match`, `tomllib`, `X | None` yok. Bütün komutlar `subprocess.run([...], shell=False)`.
2. Tanı ve hata çıktısı **stdout'a** yazılır (Package Runner stderr göstermez). Kurulum tty istemez, soru sormaz.
3. Public depoya IP adresi, Tailscale adresi, site Linux kullanıcısı, jeton, şifre yazılmaz. Belgede `<NETCUP_IP>`, `<HETZNER_IP>`, `<NETCUP_TS_IP>`, `<HETZNER_TS_IP>` yer tutucuları kullanılır; gerçek değerler sunucudaki özel yapılandırmadadır.
4. Ön yayın ortamı için İngilizce terim ve "test" kelimesi arayüzde, paket adında, etikette kullanılmaz. Paket adı `agfo-domain-manager-<MAJOR.MINOR.PATCH>.zip`, ek yok.
5. Hiçbir işlev kaybolmaz. Her sürümde önceki sürümün işlev envanteri karşılaştırılır.
6. Dönüş kodu tek başına başarı sayılmaz. Her yazmadan sonra sonuç okunarak doğrulanır (§7.1).
7. CyberPanel ve PowerDNS komutları kurulu sürümde doğrulanır. Belgedeki komut adları rehberdir.
8. **Yayın akışı:** geliştirici çalışmayı `feat/dm-<sürüm>` veya `fix/dm-<sürüm>` dalına push eder. Claude inceler, gerekirse düzeltir, `main`'e alır, tarih tabanlı etiketi (`vYYYY.MM.DD`, aynı gün ikinciyse `.2`) push eder ve GitHub Release'i çıkarır. Kullanıcı PR birleştirmez. Teslim notunda ZIP'in doğrudan indirme bağlantısı verilir.
9. Arayüz: açık tema, WCAG AA, bağlantıların altı çizili değil, kısa ve kesin etiketler, açıklama paragrafı yok, Türkçe.

---

## 1. Mevcut durum (0.5.3, 30 Kasım 2026)

### 1.1 Çalışan ve sunucuda doğrulanan

| Özellik | Durum |
|---|---|
| Kimlik doğrulamalı HTTPS panel (8825), menüden jetonlu giriş | ✓ Jeton adres çubuğundan temizleniyor, yönetici ACL'i denetleniyor |
| İki sunuculu canlı envanter (Netcup + Hetzner), arama, filtre, alan adı menüsü | ✓ |
| Sekiz hızlı işlem kartı | ✓ (Mail ve WordPress yalnız plan) |
| Tekli/toplu/CSV plan, statik site, park, yönlendirme (301/302/307/308), varsayılan sayfa | ✓ Yalnız Domain Manager'ın yönettiği dosyalarda |
| Ayrı SSL işlemi | ✓ |
| DNS Sync: Netcup birincil → Hetzner ikincil, 15 dakikalık zamanlayıcı | ✓ agfocert.net, agfocert.es, panlectic.info eşleşik |
| TXT normalizasyonu (parçalı TXT'ler bayt olarak karşılaştırılıyor) | ✓ |
| Yeni Netcup bölgesi: MASTER + Hetzner'a ALSO-NOTIFY / ALLOW-AXFR-FROM | ✓ |
| Onaylı "Mail yok" DNS uygulaması (yedek, işlem, SOA artışı, geri alma) | ✓ Kodda ve arayüzde; canlı alan adında henüz uygulanmadı |
| Site Pull toplu dışa aktarma, Netcup'a temiz geri yükleme | ✓ |
| Kuyruklu güncelleme (kilit bekler, geri alır), deterministik ZIP arşivi | ✓ |

### 1.2 Mimari (gerçekte kurulan)

- **Tek kurulum Netcup'ta.** Hetzner'a ayrı paket kurulmaz. Hetzner işlemleri Netcup'tan, Tailscale üzerinden, sıkı host anahtarı denetimli root SSH ile yürür. Hetzner'da kalıcı Domain Manager servisi yoktur.
- Uzak çağrı, gerekli modüllerin kaynağını SSH stdin ile Hetzner'daki `python3`'e verir ve `dispatch(action, "hetzner", data)` çalıştırır. İzinli eylemler: `inventory`, `apply`, `apply-web-only`.
- DNS: Netcup PowerDNS birincil (ns1.agfocert.net), Hetzner PowerDNS ikincil (ns2.agfocert.net). Bildirim Tailscale adresine gider. Her bildirimden önce önbellek temizlenir (purge), ardından NOTIFY gönderilir. Bildirim kuyruğa alındı diye ikincil eşleşmiş sayılmaz; 15 dakikalık zamanlayıcı ayrıca doğrular.
- Harici DNS'teki alan adları (ör. Directnic'teki agfocert.com) yapılandırmada `external_dns` olarak işaretlidir; DNS'lerine yazılmaz.

SPEC v2.0'daki HMAC imzalı eş servis (8825↔8825) **yapılmayacak**; SSH işçi modeli bağlayıcıdır. Gerekçe: Hetzner'da ek servis, anahtar ve port yok; tek kurulum, tek güncelleme. Bunun karşılığında SSH yetkisi daraltılacaktır (§3, A4).

### 1.3 Yalnız plan olan veya hiç olmayan

Mail kutusu açma, mail şablonu, WordPress kurulumu, silme, DNS kayıt düzenleyici, snapshot/geri dönüş (Mail yok dışında), sapma (drift) denetimi, web/SSL sağlık denetimi, korumalı liste, portföy/RDAP, kayıt firması adaptörleri, sunucular arası hosting taşıma, izsiz kaldırma.

---

## 2. Bekleyen iş emirleri (bu belgeye dahil edildi)

| Sürüm | İçerik | Durum |
|---|---|---|
| 0.5.4 | "Şimdi senkronize et" düğmesinin geri bildirimi (§4.1) | Geliştiricide, teslim edilmedi |
| 0.6.0 | Mail şablonu (§4.2) | Geliştiricide, teslim edilmedi |

Önceki 0.5.4 iş emrindeki **Firewall AI** maddesi bu belgeden çıkarıldı. Firewall AI artık `downtownck/agfosecurity` deposunda; gönderen düzeltmesi 1.7.0 ile yapıldı. `agfo-cyberpanel` deposundaki eski `agfo-firewall-ai/` dizini Domain Manager'ın konusu değildir.

---

## 3. İnceleme bulguları (0.5.3 kod + sunucu)

| No | Bulgu | Etki | Çözüm sürümü |
|---|---|---|---|
| A1 | **Hetzner'da site oluşturma yalnız hosting yapıyor** (`hosting-only`). Netcup'ta birincil bölge açılmıyor, A kaydı Hetzner'a yönlenmiyor, Hetzner'da ikincil bölge kurulmuyor. CyberPanel ayrıca Hetzner'da yerel NATIVE bölge açıyor; bu bölge ikincil modelle çakışıyor. | Hetzner'da açılan her alan adı DNS'siz kalır veya ns2'de yanlış yanıt verir | 0.7.0 (§4.3) |
| A2 | Projenin ilk hedefi olan **11 alan adını toplu park etme** canlıda hiç yapılmadı; "Mail yok" canlıda hiç uygulanmadı. | Asıl ihtiyaç karşılanmadı | 0.7.0 kabul |
| A3 | **Domain Manager'ın kendi verisi yedekte değil.** Backrest planı `/home, /etc, /root, /usr/local/lsws/conf, /var/spool/cron` yollarını alıyor; `/opt/agfo-domain-manager` ve `/var/lib/agfo/domain-manager` (yapılandırma, mail DNS yedekleri, iş geçmişi) dışarıda. PowerDNS verisi MySQL dökümüyle yedekleniyor. | Sunucu kaybında panel ayarları ve DNS değişiklik yedekleri gider | Backrest planına eklenir (Claude, sunucu tarafı); Domain Manager kurulumu bu yolları belgelemeli |
| A4 | Netcup → Hetzner **root SSH anahtarı sınırsız**: Hetzner'da istenen her Python kodu çalıştırılabilir. | Netcup ele geçerse Hetzner de geçer | 0.8.0: `authorized_keys` içinde `command=` ile tek giriş noktasına bağlanır (sabit bir `agfo-dm-remote` betiği, yalnız izinli eylemler, `from=<NETCUP_TS_IP>`, `no-pty,no-port-forwarding`) |
| A5 | "Şimdi senkronize et" bildirimsiz; rapor zaman damgası ilerlemiyor. | Kullanıcı işin olup olmadığını bilmiyor | 0.5.4 |
| A6 | Kaldırma izsiz değil (belgelenmiş istisna). | Depo `SPEC.md`'nin ZORUNLU kuralıyla çelişiyor | 1.0.0 |
| A7 | Mail DKIM'i alan adı bazında elle düzeltildi (panlectic.info `s2026`). Şablon yok, tekrar eden hata riski. | Yeni mail alan adında aynı hatalar | 0.6.0 |
| A8 | Hetzner'daki imzalayıcı yapısı (agfo.dev, cemalkara.com) belgelenmedi. | Mail şablonu Hetzner'da yanlış dosyaya yazabilir | 0.6.0 ön koşulu |

---

## 4. Sürüm gereksinimleri

### 4.1 — 0.5.4: Senkronizasyon geri bildirimi

- Düğmeye basılınca "Çalışıyor…" durumuna geçer, tekrar basılamaz.
- Kuyruktaysa "Kuyrukta, sırada N iş" yazar.
- Akış: purge → notify → Hetzner'da retrieve → SOA karşılaştırma. Her adımın sonucu iş geçmişine yazılır.
- Bitince rapor zaman damgası ilerler, tablo yeniden çizilir, tek satır sonuç gösterilir ("3 bölge eşleşik" veya hata).
- Birim testi: API çağrısından sonra zaman damgası ilerler; hata durumunda mesaj döner.

### 4.2 — 0.6.0: Mail şablonu

Kullanıcı yalnız **alan adı**, **ilk hesap** ve **profil** (Kendi sunucusu / Mail yok) girer. Gerisi şablondan uygulanır ve doğrulanır.

**Şablon** `templates/mail/self-hosted.json`; sunucu değerleri kurulumda tespit edilir, ayarlardan değiştirilebilir:

```json
{"id":"self-hosted","label":"Kendi sunucusu",
 "mx":[{"host":"@","prio":10,"target":"{mail_host}."}],
 "spf":"v=spf1 a mx ip4:{server_ipv4} ~all",
 "dmarc":"v=DMARC1; p=none; adkim=r; aspf=r",
 "dkim":{"bits":2048,"selector":"s{yyyy}","ttl":3600},"ttl":3600}
```

| Değişken | Tespit |
|---|---|
| `server_ipv4` | `ip -4 route get 1.1.1.1` |
| `mail_host` | `postconf -h myhostname` |
| `dns_mode` | Bölge bu sunucuda birincil mi (`local-primary`), değilse `external` |

"Mail yok" profili `templates/mail/none.json` olarak aynı yapıya taşınır.

**Adımlar** (her biri iş kuyruğunda ayrı adım):

1. **Ön kontrol:** mail için site gerekmez. Bölge yerel değilse kayıtlar yazılmaz, kopyalanabilir liste gösterilir, doğrulama yine çalışır. Bu alan adı için `relay_by_sender` satırı varsa uyarı. PTR `mail_host`'a çözülmüyorsa uyarı (engellemez).
2. **DKIM anahtarı:** seçici `s<yıl>`; aynı yıl yenilenirse `s<yıl>b`. 2048 bit, `/etc/opendkim/keys/<alan>/`, sahibi `opendkim`, mod 600. **Seçici asla `default` olmaz.**
3. **İmzalayıcı tabloları:** KeyTable ve SigningTable'ın `.agfo-bak-<zaman>` yedeği alınır. Alan adının eski satırları silinir, tek satır yazılır. `systemctl restart opendkim` (reload yetmez).
4. **DNS:** apex TXT'ye yazmadan önce mevcut TXT'ler okunur; `v=spf1` ile başlamayanlar (Google doğrulama vb.) korunarak set yeniden yazılır. DKIM TXT 255 karakteri aşmayan parçalarla. `_dmarc`, MX, gerekiyorsa `mail_host` A kaydı. Bölge birincil değilse birincil yapılır, ALSO-NOTIFY ns2 eklenir. Seri artışı → purge → notify.
5. **Hesap:** CyberPanel CLI ile açılır; sonuç JSON'daki `errorMessage`'dan okunur.
6. **Yeniden imza kontrolü:** hesap açıldıktan sonra tablolar tekrar okunur. CyberPanel satırı `default`'a çevirdiyse 3. adım yeniden uygulanır, olay loglanır.
7. **Yayılım:** DKIM, SPF, DMARC kayıtları ns1, ns2, 8.8.8.8 ve 1.1.1.1'den sorgulanır. Dosyadaki açık anahtarla **tam metin** karşılaştırılır (2048 bitlik anahtarların ilk karakterleri aynıdır). ns2 60 saniyede güncellenmezse retrieve tetiklenir.
8. **Yerel imza denemesi:** yerel hesaba mail gönderilir, `doveadm fetch ... HEADER Message-ID <id>` ile çekilir, `opendkim-testmsg` ile doğrulanır. Maildir'de `grep -r` kullanılmaz. `opendkim-testkey` "key OK" demesi tek başına yeterli değildir.
9. **Sonuç kartı:** SPF / DKIM / DMARC / MX / PTR / ns2 için ✓ veya ✗ ve tek satır neden. Hepsi ✓ ise not: "İlk günlerde Gmail spama atabilir; alan adının itibarı oturana kadar Postmaster Tools ile izleyin."

**Sürekli denetim:** 15 dakikalık zamanlayıcıya mail sapma denetimi eklenir. KeyTable seçicisi, DNS'teki seçici ve dosyadaki anahtar aynı olmalıdır; değilse kart kırmızı olur ve "Şablonu yeniden uygula" düğmesi çıkar. Bu düğme idempotenttir: anahtar varsa yenisini üretmez. "Anahtarı yenile" ayrı bir düğmedir: yeni seçici üretir, eski DKIM kaydını 7 gün bırakır, sonra siler.

**Ön koşul (A8):** Hetzner'daki imzalayıcı yapısı (opendkim mi, CyberPanel'in kendi düzeni mi, tablo yolları) tespit edilip `docs/mail-signing-hetzner.md` dosyasına yazılır. Ardından aynı akış Hetzner'da Hetzner'ın kendi IP'si ve `mail.agfo.app` ile çalışır.

**Mevcut alan adları:**

| Alan adı | Sunucu | Yapılacak |
|---|---|---|
| panlectic.info | Netcup | Şablon kaydı oluşturulur, sapma denetimine alınır (`s2026` korunur) |
| agfocert.net | Netcup | Sapma denetimine alınır; `default` seçicisi kullanıcı onayıyla değiştirilir |
| agfocert.com | Netcup imzalıyor, DNS Directnic'te, mail Microsoft 365 | **Dokunulmaz.** Microsoft 365 kalır; kullanıcı kararı gelene kadar yalnız salt okunur gösterim |
| agfocert.es | Netcup | **Kullanıcı kararı bekliyor**; dokunulmaz |
| agfo.dev, cemalkara.com | Hetzner | A8'den sonra sapma denetimine alınır |

### 4.3 — 0.7.0: Hetzner'da tam alan adı akışı, mevcut alan adını AGFO DNS'e alma, temel WordPress

0.7.0 ayrıntılı iş emri: mevcut alan adını AGFO DNS'e alma (BIND yapıştırma veya canlı okuma, Netcup birincil + Hetzner SLAVE, üçlü karşılaştırma, NS talimatı ve yayılım izleme) ve temel WordPress kurulumu (SPEC'teki 1.2.0'dan öne çekildi). İlk kabul alan adı agfo.net. Toplu park 0.7.x'e kaydı.

**Hetzner'da yeni alan adı (A1):**

1. Hetzner'da CyberPanel ile hosting açılır.
2. CyberPanel'in Hetzner'da açtığı yerel bölge **silinmez, devre dışı bırakılmaz;** kaydı tutulur. Bu bölge ikincil bölgeye dönüştürülür; bu mümkün değilse kullanıcıya plan gösterilip onay alınır.
3. Netcup'ta birincil bölge açılır: SOA, NS (ns1/ns2.agfocert.net), A/AAAA → `<HETZNER_IP>`, `www`. Mail profili seçilen şablondan (varsayılan "Mail yok").
4. ALSO-NOTIFY ve ALLOW-AXFR-FROM: Hetzner Tailscale adresi.
5. Hetzner'da ikincil bölge, birincil = Netcup Tailscale adresi.
6. Retrieve → SOA eşleşene kadar yoklama (zaman aşımı). İlk anda REFUSED olağandır; başarı ancak eşleşmeyle raporlanır.
7. ns1 ve ns2'ye doğrudan sorgu: A, NS, SOA, MX birebir aynı.
8. Kayıt firmasında yapılacak NS değişikliği gösterilir. Sonuç çözümleyiciden okunur; firma "kaydedildi" dese bile.
9. Ad bu sunucuyu gösterince SSL; göstermiyorsa "beklemede", günlük denetim dener.

**Toplu park (A2):** "Park" profili = park sayfası + AGFO DNS + "Mail yok" + SSL. Satır başına alan adı ve sunucu. Her alan adından sonra panel sağlığı denetlenir (`lscpd` 8090, OLS, PowerDNS). Sağlık bozulursa kuyruk durur, kalan satırlar "çalıştırılmadı" olur. Sonuç CSV'si üretilir.

### 4.4 — 0.8.0: DNS düzenleyici, snapshot, sapma, sağlık, SSH daraltma

- **DNS kayıt düzenleyici** (yalnız yerel birincil bölgeler): A, AAAA, CNAME, MX, TXT, SRV, CAA, NS listeleme/ekleme/düzenleme/silme ve TTL. Önce fark ve onay gösterilir. Yazımdan sonra SOA artışı → purge → notify → ns2 eşleşmesi doğrulanır. Korumalı alan adlarında ayrı "korumayı geçici kaldır" onayı gerekir. BIND biçiminde içe/dışa aktarma.
- **Snapshot:** her değişiklikten önce bölge, vhost, `.htaccess` AGFO blokları, SSL meta verisi ve Domain Manager kaydı `/var/lib/agfo/domain-manager/snapshots/<alan>/<zaman>.json` dosyasına yazılır. Fark görüntülenir, seçilen snapshot'a planlı geri dönüş yapılabilir.
- **Sapma denetimi (salt okunur):** CyberPanel'den veya elle yapılan değişiklikler günlük listelenir.
- **Sağlık denetimi:** delegasyon (TLD NS + glue), ns1/ns2 doğrudan sorgu, Google/Cloudflare DoH, HTTP durumu, yönlendirme zinciri, SSL bitişi. Uyarılar: eski IP'de kalmış AAAA, birden fazla SPF, DMARC yok, CAA yok, işlevsiz `_domainkey`, "CyberPanel Installed" sayfası. Mail kaydı yanlışsa "POSTA RİSKİ".
- **A4 SSH daraltma:** Hetzner'a sabit `agfo-dm-remote` betiği kurulur; `authorized_keys`'te `command=`, `from=`, `no-pty`, `no-port-forwarding` kısıtları yazılır. Netcup'tan kaynak kod gönderimi kalkar. Betik sürümü Netcup'taki sürümle eşleşmezse işlem durur ve güncelleme ister.

### 4.5 — 0.9.0: Güvenli silme ve korumalı liste

- Varsayılanlar: pasifleştir **açık**, dosyaları arşivle **açık**. Kalıcı dosya silme, DB, mail kutusu, DNS bölgesi ve SSL silme **kapalı**.
- `deleteWebsite`'ın gerçekte neyi birlikte sildiği kurulu sürümde ölçülür, `docs/cyberpanel-delete-matrix.md` dosyasına yazılır. Birlikte silinen bileşenler tek "Kalıcı sil" seçeneğinde birleşir ve uyarı hangilerinin gideceğini açıkça yazar.
- Kalıcı silmeden önce otomatik yedek alınır (site arşivi + DB dökümü, varsayılan 30 gün). Alan adı elle yazılmadan Sil düğmesi açılmaz; toplu silmede "SİL" yazılır.
- **Korumalı liste otomatik oluşur:** sunucu hostname'leri, panel adresleri, agfocert.net, ns1/ns2.agfocert.net, AGFO araçlarının `public_url` alan adları, Tailscale Funnel adı, kullanıcının işaretledikleri.

### 4.6 — 1.0.0: Kabul ve izsiz kaldırma

§7'deki kabul listesinin tamamı geçer. İzsiz kaldırma depo `SPEC.md`'ye göre manifestle yapılır; CyberPanel'e ait siteler, bölgeler, mail kutuları ve DB'ler silinmez. Snapshot ve yedekler yalnız `AGFO_DM_PURGE_DATA=1` ile silinir. Hetzner'daki `agfo-dm-remote` betiği ve `authorized_keys` satırı da kaldırılır.

### 4.7 — 1.0.0 sonrası

| Sürüm | İçerik |
|---|---|
| 1.1.0 | Diğer mail profilleri (Purelymail, Microsoft 365, Google Workspace, harici, özel). Profil DNS'ten tespit edilir, koda gömülmez. Mail kutusu, yönlendirme, catch-all |
| 1.2.0 | WordPress kurulumu (site kullanıcısı ve sitenin lsphp'siyle, SMTP yoksa uyarı), PHP sürümü (tekli/toplu), veritabanı |
| 1.3.0 | Portföy: RDAP ile kayıt bitişi, otomatik yenileme, maliyet, "kullanılmıyor" işareti. Sağlayıcı bağımlılık raporu (ör. Güzel: kayıt/NS/glue/mail). 30/14/7 gün uyarısı. Domain Rescue sihirbazı. Sapma eylemleri |
| 1.4.0 | Harici DNS/kayıt firması adaptörleri (Directnic, Cloudflare, GoDaddy). DNS içe al: mail kayıtları birebir hazır değilse NS adımına geçilmez |
| 1.5.0 | Sunucular arası hosting taşıma (Site Pull altyapısı), Güzel cPanel'deki kalan alan adlarının taşıma sihirbazı, JSON API |

---

## 5. Taşımalardan ve olaylardan öğrenilen kurallar

1. **CyberPanel CLI her zaman 0 ile çıkar.** Sonuç son JSON satırında, ölçüt `errorMessage`. `createDatabase`, `issueSSL`, `deleteWebsite` hatada da `success:1` basabilir. Her komuttan sonra sonuç ayrıca doğrulanır.
2. Site Linux kullanıcısı alan adından tahmin edilmez; site dizininin sahibinden okunur.
3. MySQL bağlantı bilgisi 600 modlu geçici defaults dosyasıyla verilir, iş sonunda silinir; şifre komut satırına yazılmaz.
4. DB dökümü `--single-transaction --routines --triggers`; view/DEFINER hatasında view'lar ayrı dökülür.
5. **PowerDNS ikincil bölgesi ilk transferden önce REFUSED döner.** Başarı ancak SOA eşleşmesiyle raporlanır.
6. **Her DNS yazımı:** seri artışı → purge → notify → ns2 doğrulaması. Bildirim kuyruğu onayı eşleşme değildir.
7. **TXT'de `replace-rrset` bütün seti siler.** Apex TXT'ye yazmadan önce mevcut kayıtlar okunur, ilgisizler korunur.
8. TXT karşılaştırması parçalar birleştirilmiş bayt üzerinden yapılır; ayrı TXT kayıtları birleştirilmez.
9. **DKIM seçicisi asla `default` olmaz.** CyberPanel `default` anahtarını yeniden üretebiliyor; Gmail eski anahtarı saatlerce önbellekte tutuyor. Anahtar değişince yeni seçici kullanılır.
10. Gönderim testinde SPF/DKIM/DMARC üçü de pass olsa bile yeni alan adının mailleri ilk günlerde spama düşebilir; bu itibar sorunudur, ayar hatası sayılmaz (panlectic.info dersi).
11. **SSL DNS'e bağlıdır;** kopyalanamaz. DNS hazır değilse "beklemede".
12. www ve çıplak ad ayrı ele alınır: iki ad için DNS, ikisini kapsayan SSL, tek kalıcı yönlendirme. www çözülmüyorsa SSL yalnız çıplak adla alınır.
13. **Var olan siteye, `index.*` dosyasına, bölgeye üzerine yazılmaz.** Plan "zaten var" diye durur.
14. Web taşınırken mail korunur: mail kayıtları NS değişmeden önce yeni DNS'te birebir hazırdır. Dış hesaptan mail testi geçmeden "Tamamlandı" denmez.
15. TTL önceden düşürülür; eski DNS'teki A kaydı da yeni sunucuya çevrilir.
16. Netcup'ta giden 25 kapalıydı; şu an doğrudan gönderim açık. Relay gerekirse `relay_by_sender` ile alan adı bazında yapılır. WordPress `wp_mail` yerel sendmail kullanır; SMTP yoksa uyarı verilir.
17. Canlı sitede deneme hesabı açılmaz.
18. Geçici erişim ve dosyalar iş bitince silinir; logda "temizlendi" satırı olur.
19. Önce plan, sonra değişiklik.
20. Kayıt firması "kaydedildi" dese de sonuç çözümleyiciden okunur (Directnic NS formu sessizce reddetmişti).
21. Uzun süren DNS işleri kilidi 7,5 saniyeden uzun tutabilir; güncelleme kilidi bekler, servisi durdurmaz (0.5.1 dersi).
22. Güvenlik duvarı (CrowdSec) ziyaretçi yasaklayabilir; sağlık denetimi "erişilemiyor" bulgusunda önce sunucunun yasak listesine bakılmasını önerir.

---

## 6. Güvenlik

- Standart AGFO tabanı: PBKDF2-SHA256 şifre, IP başına kaba kuvvet kilidi, HttpOnly + SameSite=Strict + IP bağlı çerez, CSRF başlığı, Origin denetimi, `allow_ips`, yönetici ACL'iyle doğrulanan menü jetonu.
- DNS incelemeleri oturuma bağlıdır ve 15 dakikada geçersizleşir. Plan parmak izi değişirse onay geçersiz olur.
- Alan adı, URL ve argümanlar beyaz liste doğrulamasından geçer. `.htaccess`'e kaçışsız girdi yazılmaz. Dosya işlemlerinde `realpath` site kökünün içinde olmalıdır.
- Şifre ve jetonlar loglara, iş kayıtlarına ve hata mesajlarına sızmaz.
- Yapılandırma dosyaları root ve 600 modunda tutulur.
- SSH: sıkı host anahtarı denetimi; 0.8.0'dan itibaren zorunlu komutla sınırlandırılmış anahtar (A4).

---

## 7. Kabul

### 7.1 Doğrulama ilkesi
Her yazmadan sonra sonuç okunarak doğrulanır.

### 7.2 Otomatik testler
Mevcut 254 birim testi korunur. Her sürüm kendi maddeleri için test ekler. `python3.8 -m py_compile` ve `bash -n` temiz olmalı. Depoda IP, `shell=True` ve yasaklı terim bulunmamalı.

### 7.3 Sunucu kabulü (sıra: Netcup → Hetzner)

1. Yeniden kurulumda ayarlar, jetonlar ve iş geçmişi korunur; menü girdisi tektir.
2. "Şimdi senkronize et" ile zaman damgası ilerler, sonuç satırı görünür (0.5.4).
3. Mail şablonu ayrı bir alan adında (ör. `dm-deneme.agfocert.net`) uygulanır. Gmail'de `dkim=pass header.s=s2026`, `spf=pass`, `dmarc=pass` görülür. Önceden var olan doğrulama TXT'si silinmez. İkinci hesap açılınca seçici değişmez. Şablon iki kez uygulanınca yeni anahtar üretilmez (0.6.0).
4. Hetzner'da yeni alan adı: §4.3'ün dokuz adımı. ns1 = ns2 (SOA ve kayıtlar), ilk REFUSED retrieve sonrası düzelir (0.7.0).
5. **11 alan adı toplu park:** her biri için Netcup birincil + Hetzner ikincil, SOA eşit, Null MX + `v=spf1 -all` + DMARC reject, park sayfası. DNS'i yönlenenlerde SSL var, diğerleri "beklemede" (0.7.0).
6. Var olan alan adını ekleme denemesi: plan durur, hiçbir şey değişmez.
7. Yönlendirme ekleme ve kaldırma: `.htaccess`'te başka satır değişmez.
8. Toplu işin ortasında servis yeniden başlatılır: iş kaldığı yerden devam eder. Panel bozulma simülasyonunda kuyruk durur.
9. DNS düzenleyiciyle kayıt değişikliği yapılır: ns2 eşleşir, snapshot'a dönüş önceki duruma getirir (0.8.0).
10. Silme varsayılanlarla yalnız pasifleştirme + arşiv yapar; korumalı alan adı silinemez (0.9.0).
11. Tam kaldırma: `agfo-trace-check` temiz, siteler ve bölgeler yerinde, diğer araçların menüsü sağlam (1.0.0).

---

## 8. Kurulum ve işletim

- Kurulum: Netcup'ta Package Runner → `bash install.sh`. Hetzner'a ayrı kurulum yok; 0.8.0'dan itibaren `agfo-dm-remote` betiği Netcup kurulumu tarafından SSH ile Hetzner'a yerleştirilir ve manifeste yazılır.
- Port 8825; Tailscale adresine de bağlanabilir. Netcup'ta port firewalld/ufw ile açılır, manifeste `via` yazılır.
- Menü: kendi işaretli bloğu ve Django etiketi. CyberPanel güncellemesi şablonu ezerse kurulum yeniden çalıştırılır.
- Güncelleme: kuyruklu, kilit bekler, geri alır. Durum dosyası `/var/lib/agfo/domain-manager/upgrade-status.json`.
- **Yedek:** `/opt/agfo-domain-manager` ve `/var/lib/agfo/domain-manager` gecelik Backrest planına dahil edilmelidir (A3). PowerDNS verisi MySQL dökümüyle zaten yedeklenir.
- Teslimde: ZIP indirme bağlantısı, kurulum komutu, CHANGELOG, sunucuda kontrol komutları (`upgrade-status.json`, `VERSION`, `menu-status.json`, `dns_timer.py verify`).

---

## 9. Kullanıcı kararı bekleyen konular

| Konu | Not |
|---|---|
| agfocert.com mail/DKIM | DNS Directnic'te, mail Microsoft 365. Netcup'taki imzalama ve DMARC `p=quarantine` için karar bekleniyor |
| agfocert.es DKIM | Netcup imzalıyor, DNS'te DKIM yok |
| agfocert.net seçicisi | `default` → `s2026` geçişi |
| Güzel cPanel'deki kalan alan adları | Hangisi Netcup'a, hangisi Hetzner'a; Güzel iptalinden önce ns1/ns2.agfocert.net glue kayıtlarının yeri (agfocert.net'in kayıt firması) çözülmeli |
| 11 park alan adının listesi | 0.7.0 kabulü için kesin liste ve sunucu seçimi |
