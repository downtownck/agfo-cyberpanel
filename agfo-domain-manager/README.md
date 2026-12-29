# AGFO Domain Manager 0.8.11

**Tek kurulum Netcup'ta.** `agfo-domain-manager-0.8.11.zip` paketi yalnız Netcup üzerindeki **CyberPanel → AGFO Package Runner** ile yüklenir; kökteki `install.sh` çalışır. Panel, menü, kalıcı kuyruk, sürüm arşivi ve 15 dakikalık zamanlayıcı Netcup'ta kalır. Hetzner işlemleri, mevcut özel SSH anahtarı ve sıkı sunucu anahtarı denetimiyle **Tailscale üzerinden** yürütülür. Hetzner'a ayrı ZIP, Domain Manager paneli, zamanlayıcısı veya portu kurulmaz.

0.5.4 DNS Sync düzeltmeleri ve 0.6.0 mail şablonu bu sürümün tabanındadır. Yönetilen Netcup 0.4.x, 0.5.x ve 0.6.x kurulumları ayarları korunarak kuyrukta yükseltilir. `/var/lib/agfo/server.json` kimliği Hetzner ise kurulum, yükseltme kuyruğu ve bağımsız panel başlatma yazma işleminden önce durur. Önceden kurulmuş Hetzner kopyası uzaktan otomatik kaldırılmaz; mevcut yerel güvenli kaldırma yolu korunur.

## 0.8.11

`/etc/agfo/korunan-kutular.json` içindeki kutular silinemez.

## 0.8.10

Giden kopya yalnız gerçekten gönderilen maillerde çıkar; başka sunucunun yönlendirdiği gelen mail sayılmaz.

## 0.8.9

`op=sent-copies`, `sent-copy`: Purelymail kutularının gönderdiklerinin kopyası. Gönderilmiş klasörü dakikada bir okunur; yeni mailler kutunun kendi adıyla tek adrese gider.

## 0.8.8

`op=routes`, `route-in`, `route-out`: gelen postayı yönlendirme (kutuda kopya bırakarak ya da bırakmadan, `*@alan` ile tümü) ve gönderilenlerin gizli kopyası.

## 0.8.7

`op=webmail-purelymail`: Purelymail kutusunu SnappyMail’de tek tıkla açar.

## 0.8.6

`op=all`: sunucudaki bütün mail adresleri tek istekte.

## 0.8.5

- `op=probe` maili sunucunun SMTP girişinden verir; yerel sendmail alıcı sınırına takılmaz.

## 0.8.4

- Mail adresleri: alan adının kendi mail adı (`mail.<alan adı>`) listede döner; `op=probe` adrese sunucu içinden deneme maili atar, geldiğini doğrular ve siler.

## 0.8.3

- Panel kilitlenmesi düzeltildi: sessiz kalan tek bir bağlantı TLS el sıkışmasında bütün paneli durdurabiliyordu. El sıkışma artık bağlantının kendi iş parçacığında, 10 sn sınırla yapılır.

## 0.8.2

- Mail adresleri için tek tıkla webmail: `op=webmail` tek kullanımlık SnappyMail giriş bağlantısı döndürür (bkz. `webmail/README.md`).

## 0.8.1

- Mail hesabı şifresi `-` ile başladığında hesap açılamıyordu; düzeltildi.

## 0.8.0

- Mail adresleri: `POST /mail/accounts` ile adres listeleme, ekleme, şifre değiştirme ve silme (Netcup yerel, Hetzner Tailscale üzerinden). AGFO Domain Center "Mail adresleri" ekranı bu ucu kullanır.

## 0.7.7

- Mail kurulumu DKIM anahtar klasörünü 750 izinle açar; eskiden 700 kalan klasörleri de onarır. OpenDKIM anahtarı okuyabilir.
- DNS kayıtları pdnsutil 4.x için bölgeye göre göreli adla yazılır.

## 0.7.6

- Panel başlığındaki sürüm kurulu VERSION dosyasından okunur.

## 0.7.5

- Mail yok DNS incelemesi Tailscale üzerinden bağlanan Hetzner eşini kabul eder (kimliği doğrulanırsa).

## 0.7.4

- Netcup'ta CyberPanel'in kendi ns1/ns2.<alan adı> çiftiyle açtığı yeni bölgeler AGFO NS/SOA'ya çevrilir.
- Netcup'ta DNS adımı yarım kalan site kayda alınır; aynı plan yeniden uygulanınca bölge kurulumu tamamlanır.

## 0.7.3

- Yönlendirme doğrulaması yalın alan adı hedefini (https://ornek.com) doğru karşılaştırır.
- Yeni AGFO DNS bölgelerinde SOA ns1.agfocert.net / hostmaster.agfocert.net olarak yazılır.

## 0.7.2

- Seçilen PHP sürümünün lsphp ikilisi yoksa site açılmaz; kurulu sürümler bildirilir.
- Yeni site açıldıktan sonra web adımı başarısız olursa site kayda alınır; aynı plan yeniden uygulanınca DNS dahil kaldığı yerden sürer.

## 0.7.1

- Hetzner'da Domain Ekle: Netcup birincil + Hetzner ikincil DNS otomatik kurulur.
- Pasifleştir / sil: alan adı menüsü → Siteyi oku → Pasifleştir, Geri aç veya yedekli Kalıcı sil.

## 0.7.0

- WordPress kur: alan adı menüsü veya hızlı işlem kartı → Planla → WordPress'i kur. Yönetici şifresi bir kez gösterilir.
- AGFO DNS'e al: alan adı menüsü → Kayıtları oku → Netcup'a yaz ve ns2'yi bağla → Karşılaştır. Hepsi ✓ olunca kayıt firmasında NS ns1/ns2.agfocert.net yapılır.

## Tek merkezde iki sunucu

| Bileşen | Yer |
|---|---|
| HTTPS panel, CyberPanel menüsü, oturum ve jeton | Netcup |
| İş kuyruğu, plan onayı, geçmiş ve güncelleme | Netcup |
| Birincil DNS / ikincil DNS | Netcup / Hetzner |
| Hesap, özel DKIM anahtarı ve imzalayıcı | Hesabın gerçek sunucusu |
| Uzak uygulama kaynağı | SSH stdin ile geçici özel dizine; çağrı sonunda temizlenir |
| Uzak devam kayıtları ve teslim edilmemiş hesap bilgisi | Hetzner'da özel `/var/lib/agfo/domain-manager/ssh-mail` altında |
| Mail sapma denetimi | Netcup zamanlayıcısı, iki sunucudan kanıt toplar |

Uzak devam dizini bir servis veya ikinci iş kuyruğu değildir. Kesilen SSH yanıtından sonra aynı işi yeniden tanımak için işlem makbuzu, kayıt, ayar ve gerekli kurtarma verisini tutar. DKIM özel anahtarı Hetzner'dan taşınmaz. Hesap şifresi ayrı yanıtla Netcup'taki özel dosyaya yazılıp dosya ve dizin diske eşitlenir, tekrar okunur ve teslim özeti doğrulanır; ancak ardından uzak teslim alındısı gönderilir. Plan ve geçmiş şifre içermez.

SSH hedefi paylaşımlı Tailscale IPv4 aralığında olmalıdır. Kurucu gerçek eş envanterini, mevcut SSH sunucu anahtarını ve hedefin ns2 kimliğini doğrular. Eski yapılandırma genel adresi kullanıyorsa o adres yalnız mevcut **HostKeyAlias** kaydını doğrulamak için korunabilir; bağlantı Tailscale adresine yapılır. Doğrulanamayan bağlantıda otomatik anahtar kabulü ve genel ağa dönüş yoktur. Kaynak kodu gönderen mevcut SSH modeli SPEC v3'e uygundur; `authorized_keys command=` ile kalıcı uzak giriş noktası 0.8.0 kapsamıdır.

0.6.2, açıkça belirtilmiş bir sunucu anahtarı adını korur. Böyle bir ayar yoksa yalnız tanınmayan anahtar kaydı için mevcut eski hedef, Tailscale adresi ve `ns2.agfocert.net` adı üzerinden sıkı doğrulama yapılır. Değişmiş anahtar veya makine kimliği, reddedilen oturum ve ağ hatası başka ad denenerek aşılmaz. `known_hosts` dosyası ve uzak SSH ayarları değiştirilmez. [OpenSSH HostKeyAlias](https://man.openbsd.org/ssh_config#HostKeyAlias) bağlantı adresi ile güvenilir anahtarın kayıt adını ayırır.

## Mail şablonu

Mail formunda yalnız **Alan adı**, **İlk hesap**, **Profil** bulunur. Profil **Kendi sunucusu** veya **Mail yok** olabilir. Toplu giriş `alan_adı,hesap` biçimindedir. Envanter satırından açılan işlem sunucuyu korur. Genel form, iki sunucunun gerçek CyberPanel/mail envanterini karşılaştırır; birden fazla olası sahip varsa tahmin ederek uygulamaz. Mail ayarları ayrı bölümde sunucuya göre düzenlenir.

**Planla** özel durum görüntüsünü ve parmak izini üretir. **Uygula** aynı planı Netcup kuyruğuna ekler. Dokuz adım ayrı kaydedilir:

| Sıra | Adım | Doğrulama |
|---|---|---|
| 1 | Ön kontrol | CyberPanel alan adı, sunucu, DNS yetkisi, plan parmak izi, relay ve PTR |
| 2 | DKIM anahtarı | 2048 bit; yeni seçici `s<yıl>`, sonraki anahtar `s<yıl>b` |
| 3 | İmzalayıcı tabloları | Alan adına ait satırlar, zamanlı yedek, OpenDKIM yeniden başlatma |
| 4 | DNS kayıtları | SPF dışı apex TXT korunur; MX/DMARC/DKIM; seri artır → purge → notify |
| 5 | Mail hesabı | CyberPanel JSON `errorMessage` ve hesabın oluştuğunun tekrar okunması |
| 6 | Yeniden imza kontrolü | Hesap açılışı sonrası değişen seçici geri düzeltilir ve kaydedilir |
| 7 | Yayılım | ns1/ns2 ve genel çözümleyiciler; tam DKIM anahtarı ve SOA eşleşmesi |
| 8 | Yerel imza denemesi | Yerel hesaba ileti, Message-ID ile doveadm, gerçek ileti üzerinde opendkim-testmsg |
| 9 | Sonuç kartı | SPF / DKIM / DMARC / MX / PTR / ns2; her biri için kısa neden |

Hetzner hesabının anahtarı, imzalayıcısı ve hesabı Hetzner'da işlenir. DNS yetkisi Netcup'taki mevcut birincil bölgedeyse kayıtlar yalnız Netcup'ta yazılır. Hetzner işçisi etkili olarak `external` DNS modundadır: ikincil bölgeye mail kaydı yazamaz. Harici DNS'te hiçbir DNS yazması yapılmaz; tam kopyalanabilir kayıt listesi ve doğrulama sonucu gösterilir. DNS yetkisi ve posta sunucusu birbirinden bağımsızdır.

Mail için site oluşturulmaz. Var olan CyberPanel alan adı veya alt alan adı kaydı kullanılır. Alt alan adının kayıtları mevcut yetkili üst bölgede tutulabilir. Yeni Hetzner hosting + Netcup birincil bölge kurma akışı 0.7.0 kapsamındadır; bu sürüm eksik ikincil bölgeyi mail yayılımı sırasında oluşturmaz.

İkincil 60 saniyede eşleşmezse doğrulanmış mevcut ikincilde `retrieve` tetiklenir, ardından kayıtların tamamı ve SOA yeniden sorgulanır. Komutun başarılı çıkması tek başına başarı değildir. Birincil türe geçiş, bildirim hedefi, seri artışı, kayıt yazımı, geri alma ve eski DKIM silme sonucu okunarak doğrulanır.

Şablonlar `/opt/agfo-domain-manager/templates/mail/self-hosted.json` ve `none.json` içindedir. `*.source.json` dosyaları değişkenli kaynakları saklar. Genel IPv4, Postfix adı ve imzalayıcı yolları gerçek sunucudan tespit edilir; adres ve kimlik bilgileri kaynak ZIP'e yazılmaz. Uzak kaynak paketi Netcup'a göre doldurulmuş şablonu Hetzner'a kopyalamaz; değişkenli kaynak şablonu Hetzner ayarlarıyla oluşturur.

## İmzalayıcı incelemesi ve mevcut alan adları

Hetzner self-hosted planından önce salt okunur yetenek denetimi çalışır: gerçek OpenDKIM yapılandırması, KeyTable/SigningTable türleri ve yolları, gerekli araçlar, servis etkinliği, Postfix yerel gönderim milter bağlantısı okunur. Uygun olmayan yapı değiştirilmez. Kanıt özel `mail-hetzner-capabilities.json` dosyasındadır. Plan ve her uzak adım bu kanıtın güncel kimliğini doğrular. Yöntem ve canlı inceleme durumu [Hetzner imzalayıcı belgesinde](docs/mail-signing-hetzner.md) bulunur.

- `panlectic.info` mevcut `s2026` ile, `agfocert.net` mevcut seçicisiyle denetime alınır. Çalışan `default` kendiliğinden değiştirilmez; yalnız açık **Anahtarı yenile** işlemi yeni seçici üretir.
- `agfo.dev` ve `cemalkara.com` Hetzner'ın gerçek imzalayıcı yapısı doğrulandıktan sonra salt okunur denetime alınır.
- `agfocert.com` ve `agfocert.es` kullanıcı kararı bekler. Şablon, kayıt değişikliği ve otomatik eski anahtar temizliği uygulanmaz; Microsoft 365 ve Directnic seçimi korunur.

15 dakikalık tek zamanlayıcı önce iki sunucunun mail denetimini kaydeder, sonra DNS eşitlemesini çalıştırır. Denetim ileti göndermez. Güncel uzak kanıt alınamazsa eski yeşil kart başarı olarak gösterilmez. **Şablonu yeniden uygula** var olan anahtarı kullanır; **Anahtarı yenile** eski DKIM kaydını en az yedi gün bırakır. Silme, yeni anahtarın gerçek imzalayıcıda ve DNS'te sağlıklı olmasıyla ve eski kaydın bu işin bıraktığı kayıt olmasıyla sınırlıdır. Silme iki DNS sunucusunda doğrulanmadan tamamlandı sayılmaz.

## Kuyruk, geri alma ve sağlık

Her alan adı, sunucu ve adım ayrı kayıt taşır. **Devam et**, **Geri al**, **Terk et** korunur. Uzak iş makbuzu kaynak ve plan parmak izine bağlıdır; tamamlanmış anahtar/hesap adımı tekrar çalışmaz. Açık devam işleminde yayılım, gerçek ileti ve sonuç doğrulaması yeniden yapılabilir. Merkez DNS kayıtları ve uzak imzalayıcı için ayrı checkpoint tutulur.

Geri alma yalnız hâlâ bu işin yazdığı değeri taşıyan kayıt ve satırları geri getirir. Başka işlemin değişikliği korunur. İkincil doğrulaması bekleniyorsa geri alma tamamlandı sayılmaz. Mail kutuları, iletiler ve kurtarma için gereken özel anahtarlar otomatik silinmez. Her alan adından sonra ilgili sunucuların servisleri denetlenir; sağlık bozuksa aynı toplu işin kalan alan adları başlatılmaz.

## Korunan işlevler

İki sunuculu envanter, arama/filtre, sekiz hızlı işlem, tekli/toplu/CSV plan, park, statik site, özel varsayılan sayfa, 301/302/307/308 yönlendirme, ayrı SSL, Site Pull aktarımı ve Netcup'a güvenli geri yükleme korunur. Mevcut DNS Sync TXT normalizasyonu, dış sağlayıcı istisnaları, yeni Netcup bölgesinin birincil kurulması, manuel purge → notify → retrieve → SOA geçmişi ve düğmenin kuyruk/çalışıyor/sonuç geri bildirimi korunur.

CyberPanel menüsündeki jetonlu giriş, yönetici ACL denetimi, IP'ye bağlı oturum, şifre, menü jetonu ve jetonun adres çubuğundan temizlenmesi korunur. Yükseltme mevcut şifreyi veya jetonu değiştirmez. Sürüm arşivi deterministiktir; aynı kaynak aynı ZIP baytlarını üretir.

## Kurulum, yedek ve yayın

Netcup'ta Python 3.8+, CyberPanel, PowerDNS/MySQL istemcisi, `dig`, systemd, Tailscale ve mevcut doğrulanmış SSH anahtarı gerekir. Mail işlemi mevcut Postfix/Dovecot/OpenDKIM düzenini doğrular; posta yığınını kurmaz veya değiştirmez.

Yönetilen yükseltme çalışan işi durdurmadan en fazla 25 dakika kilit bekler. Runner'ın **kuyrukta** demesi **kuruldu** anlamına gelmez. Gerçek sonuç `/var/lib/agfo/domain-manager/upgrade-status.json` içindedir. Dosyalar, menü, yerel HTTPS ve yüklenmiş zamanlayıcı doğrulanır; işlem hatasında sahipliği doğrulanan önceki dosyalar geri alınır. Bilerek durdurulmuş zamanlayıcı durumu korunur.

SSH kontrolü, çalışan panel ve zamanlayıcı durdurulmadan önce yapılır. Kontrol başarısızsa kurulu sürüm ve ayarlar değiştirilmez; durum dosyası kısa hata nedenini gösterir. Kontrolden sonra yapılandırma veya SSH özel anahtarı değişirse eski doğrulamaya dayanarak yazılmaz.

Paketin açıldığı dizinden salt okunur bağlantı kontrolü:

```bash
sudo python3 ./ssh_transport.py check
```

Bu komut yapılandırmayı veya güvenilir anahtarları yazmaz ve uzak tarafta yalnız kimlik bilgisi okur. Kurulumdan sonra aynı komut `/opt/agfo-domain-manager/ssh_transport.py` yoluyla kullanılabilir. Anahtar gerçekten değişmişse önce yönetici bağımsız olarak sunucu anahtarını doğrulamalıdır; kurucu bu güven kararını kendiliğinden vermez.

Backrest kapsamına Netcup'taki `/opt/agfo-domain-manager` ve `/var/lib/agfo/domain-manager` eklenmelidir. Uzak devam verisi için Hetzner'daki `/var/lib/agfo/domain-manager/ssh-mail`, mevcut anahtar ve imzalayıcı yapılandırması da yedek kapsamında doğrulanmalıdır. Ayrıntı [yedek belgesindedir](docs/backup.md). Kurucu Backrest planını kendiliğinden değiştirmez.

SPEC v3 yayın akışı uygulanır: **inceleme dalı → Claude kontrolü → main → tarih etiketi → GitHub Release**. Dal iş akışı yalnız doğrular; durum yazmaz ve yayın yapmaz. Release iş akışı tarih etiketi ile kaynağın main üzerinde birleşmiş olmasını denetler. Eski doğrudan dal yayını kapatılmıştır. Tam ZIP ve kaynak aynı inceleme dalında bulunur; eski 0.6.0 arşivi ve yayımlanmış sürüm değiştirilmez.

Yerel doğrulama canlı kabulün yerine geçmez. Canlı A8 incelemesi, Netcup/Hetzner deneme alanları, ikinci hesap, apex TXT, ns2 ve Gmail SPF/DKIM/DMARC başlıkları kontrol sonrası gerçek sunucularda doğrulanır. [0.6.2 teslim notu](docs/0.6.2-delivery.md) kapsamı ve doğrulama sınırlarını belirtir.
