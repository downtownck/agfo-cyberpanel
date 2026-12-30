# AGFO Remote — Değişiklikler

## 2.26.0 — 2026-12-30
- Pano üst çubuğunda "Kayıtlar" bağlantısı: AGFO Kayıtlar yetkisi olanlara görünür, yanında kişiye atanmış açık kayıt sayısı yazar. Ayrıca giriş istemez. Program (Windows) değişmedi; AGFO Remote içindeki Pano sayfasında da görünür.
## 2.25.1 — 2026-12-29
- Güncelleme: kullanıcı klasör adında Türkçe harf (ş, ğ, ı…) olan bilgisayarlarda yeni sürüm kopyalanamıyor ve program yeniden açılamıyordu ("Windows tarafından bulunamıyor"). Düzeltildi.
## 2.25.0 — 2026-12-29
- Kilit ekranı desteği (güvenilir bilgisayarlar, yönetici modu): Windows kilit ekranı ve yönetici onay (UAC) penceresi uzaktan görülür, şifre yazılabilir. Bilgisayar açılışında SYSTEM hesabıyla çalışan "AGFO Remote Sistem" görevi ve oturumdaki ekran yardımcısı ile; sistem kopyası Program Files altında tutulur.
- Oturum çubuğuna Ctrl+Alt+Del düğmesi.
## 2.24.2 — 2026-12-26
- Panel adresinde canlı bağlantı, Tailscale kuralından geçen giriş sayfasının verdiği imzalı izinle açılır (adres başlığına güvenilmez).
## 2.24.1 — 2026-12-26
- Panel adresinde canlı bağlantı (websocket) da yalnız kişisel Tailscale cihazlarından açılır.
## 2.24.0 — 2026-12-26
- AGFO Panel içinde açılış: panelle aynı alan adında ikinci alt alan adı (`AGFO_RMT_PANEL_HOST`, `AGFO_RMT_PANEL_ORIGIN`). Mevcut adres ve programların bağlantısı değişmez.
## 2.23.1 — 2026-12-12
- Pano tarayıcısı: kütüphane alınamazsa Pano sayfası her açılışta yeniden denenir.
## 2.23.0 — 2026-12-12
- Pano, AGFO Remote içinde açılıyor (Edge WebView2). Kütüphane iş sunucusundan indirilir; yoksa eski Pano sayfası kullanılır.
- Remote ile web Pano tek giriş: programın Pano hesabı tarayıcıya, tarayıcıdaki giriş programa aktarılır.
- Pano ile Görevler arasında geçiş: Pano üst çubuğunda "Görevler", Görevler menüsünde "Pano".
- Pano girişi Görevler (Vikunja) oturumunu da açar; Görevler'de oturum varsa Pano yeniden şifre istemez.
- Takvim eşitlemesi salt okunur: Excel/Google takvimlerine yazılmaz ("agfo-pano-excel yazma ac" ile açılır).
## 2.22.5 — 2026-12-12
- Çok görevli takvim konularında her denetçinin takvim tarihi söz olarak gösterilir (web pano, ortak takvim, PANO sayfası). Program 2.7.1: takvimden gelen söz tarihi Pano sayfasında görünür.
## 2.22.4 — 2026-12-12
- Takvim: aynı denetim/eğitim birden fazla denetçinin satırındaysa Pano'da tek konu olur, tüm denetçiler görevli olarak atanır. Web pano açılırken "Pano yükleniyor…" gösterir.
## 2.22.3 — 2026-12-12
- Takvim eşitlemesi: Vikunja'nın "database is locked" yanıtında yeniden denenir; ataması yarım kalan konular sonraki turda tamamlanır; aynı anda iki eşitleme çalışmaz.
## 2.22.2 — 2026-12-12
- Pano takvim kaynakları: bağlantısı herkese açık takvim dosyaları (ör. Google Drive'daki 2027 takvimi) oturum açmadan okunur (agfo-pano-excel acik-ekle <link>). Pano'ya önümüzdeki 60 güne kadar başlayan maddeler gelir; gün ilerledikçe yenileri eklenir.
## 2.22.1 — 2026-12-12
- Excel okuyucu: takvimin altındaki renk açıklamaları ve "x" işaretleri konu olmaz; birden fazla denetçili satırlar (Ad / Ad) her eşlenen kişiye atanır; eşleme sonradan eklenince var olan konular da atanır.
## 2.22.0 — 2026-12-12
- AGFO Pano ↔ online Excel denetim takvimi (Microsoft Graph, 10 dakikada bir): takvimdeki denetimler, Evrak Hazırlama / İlgililere Gönderim ve HATIRLATMA hücreleri Pano'da konu olur (eşlenen denetçiye atanır, takvim tarihi söz sayılır); Pano'nun açık konuları Excel'de ayrı "PANO" sayfasına yazılır, takvim sayfalarına dokunulmaz. Komut: agfo-pano-excel (ayar, giris, esle, esleme, senkron).
## 2.21.0 — 2026-12-12
- AGFO Pano ortak takvimi: açık konuların söz tarihleri (ve son tarihleri) gizli bir ICS adresinden yayınlanır; 10 dakikada bir yenilenir. Google Takvim'de "URL ile ekle" ile abone olunur. Etkinlikte ilerleme, görevliler, söz durumları, son nabız ve pano bağlantısı yer alır.
## 2.20.1 — 2026-12-12
- Web pano: dar ekranda radar küçük gösterilir.
## 2.20.0 — 2026-12-12
- Program 2.7.0: İşler sayfası Pano oldu — size çağrılan konular söz/nabız durumuyla, panoya konu asma, göreve çağrılınca bildirim; satıra tıklayınca konu web panoda açılır. Ekran çubuğunda Panoya ekle: uzak ekranın görüntüsü yeni ya da var olan bir konuya eklenir.
- Web pano: #k<id> ile gelen konu açılır; eklenen ekran görüntüleri konuda gösterilir.
## 2.19.0 — 2026-12-12
- AGFO Pano (https://is.<alan adı>/pano/): konular panoya asılır; yönetici kişileri göreve çağırır; görevli kendi tarihiyle söz verir ve kısa nabız yanıtlarıyla ilerlemeyi işaretler; hareketsiz konular tozlanıp aşağı kayar; yönetici radarı söz tarihine yakınlığı ve nabız tazeliğini gösterir. Kök adres panoya açılır.
- Kişi ekleme: agfo-pano-kisi <kullanıcı> <e-posta> (hesap + AGFO ekibi).
## 2.18.1 — 2026-12-12
- Program 2.6.1: 2.6.0 derleme hatası düzeltildi.
## 2.18.0 — 2026-12-12
- Program 2.6.0: İşler sayfası (AGFO İşler). Hesap bir kez bağlanır (parola saklanmaz, programa özel anahtar oluşturulur); size atanan açık işler, yeni iş ekleme (proje, son tarih), tamamlama, tarayıcıda açma; size yeni iş atanınca bildirim.
## 2.17.2 — 2026-12-12
- AGFO İşler: AGFO renkleri, giriş sayfasındaki Vikunja maskotu ve sunucu değiştirme satırı kaldırıldı; bağlantılar altı çizgisiz.
## 2.17.1 — 2026-12-12
- İş takibi AGFO markasıyla: ad "AGFO İşler", AGFO logosu ve simgeleri (Vikunja önünde nginx; arayüz metinleri kurulumda markalanır, Türkçe ekleri düzeltilir). AGPL gereği alt bilgide kaynak kod bağlantısı kalır.
- Yeni alt alan adında Let's Encrypt sertifikası birkaç kez denenir (DNS yayılması).
## 2.17.0 — 2026-12-12
- İş takibi: Vikunja 2.8.0 (Docker) https://is.<ana alan adı> alt alan adında kurulur; kayıt kapalı, ilk hesap kurulumda oluşturulur (parola config/is-admin.txt). Kaldırmada kapsayıcı, veri ve alt alan adı silinir.
- Hub, iş takibi adresini programlara bildirir.
## 2.16.0 — 2026-12-12
- Program 2.5.0: yönetici modu. Güvenilir bilgisayarı olan makinede program, bir kez verilen Windows onayıyla kurulan görevle yönetici yetkisiyle çalışır; uzaktan yönetici pencereleri kullanılabilir. Ekran çubuğunda Yönetici PowerShell düğmesi (yalnız güvenilir bilgisayardan; onay penceresi çıkmaz). Toplantı penceresi yönetici modunda normal yetkiyle açılır.
- Hub: oturum başlangıcında izleyicinin kimlik doğrulaması ekran sahibine bildirilir.
## 2.15.7 — 2026-12-12
- Program 2.4.6: ekran oturumunda donma — görüntü onayı 3 sn gelmezse beklemeyi bırakıp tam kare gönderir; yerel ağ bağlantısı 20 sn içinde iki kez takılırsa kapatılıp sunucu yoluna geçilir. Yerel ağda yazma en çok 5 sn bekler.
## 2.15.6 — 2026-12-12
- Program 2.4.5: simgeyi .exe'ye gömen derleme ile derlenen ilk sürüm (görev çubuğu simgesi).
## 2.15.5 — 2026-12-12
- Program 2.4.4: 2.4.1–2.4.3 bilgisayarlarda derlenemiyordu ([STAThread] yanlış yerdeydi); düzeltildi.
- Kurulum, MeshCentral sürümü değişmedikçe hub'ı ve geçidi durdurmaz (her kurulumda bağlantılar kopuyordu).
## 2.15.4 — 2026-12-12
- Program 2.4.3: program simgesi .exe'ye gömülür (görev çubuğunda varsayılan simge yerine AGFO Remote simgesi). Derleme sırasında simge dosyası üretilir; ilk kurulum paketinde agfo.ico gelir.
## 2.15.3 — 2026-12-12
- Kurulum, açık ekran/dosya oturumu varken hub'ı yeniden başlatmaz; oturumlar bitince (en çok 6 saat bekleyerek) yeniden başlatır.
- Program 2.4.2: sunucu yeniden başlarken doğrudan bağlantı yanlışlıkla 10 dk kapatılmıyordu — artık yalnızca web yolu çalışıp doğrudan yol çalışmıyorsa kapatılır.
## 2.15.2 — 2026-12-12
- Hub, yeni program sürümü kurulunca bağlı programlara kendisi bildirir; güncelleme için hub'ın yeniden başlaması (bağlantıların kopması) gerekmez.
## 2.15.1 — 2026-12-12
- Program 2.4.1: program zaten açıkken yeniden başlatılınca "zaten açık" uyarısı yerine açık olan pencere öne gelir.
## 2.15.0 — 2026-12-11
- Bağlantı kopmaları: programlar artık sunucuya web sunucusunu (OpenLiteSpeed) atlayan doğrudan TLS portundan (8833) bağlanır; sunucudaki başka işler web sunucusunu yeniden başlatınca bağlantı kopmaz. Port kapalıysa eski yola döner.
- Kurulum hub'ı, geçidi ve web sunucusunu yalnızca ilgili dosya ya da ayar değiştiyse yeniden başlatır; her güncellemede bağlı programlar düşmez.
- Hub, kopan her bağlantının nedenini (kapanış kodu, ping yanıtsızlığı, bağlantı yolu) kayda yazar.
- Program 2.4.0: doğrudan bağlantı, başarısız olursa 10 dk web yolu.
## 2.14.7 — 2026-12-11
- Kurulum: yeni toplantı bitiş sayfası henüz yokken marka dosyalarının özeti alınırken kurulum duruyordu (pipefail) — düzeltildi.
## 2.14.6 — 2026-12-11
- Toplantıdan ayrılma: kırmızı ahizeye basınca AGFO'nun "Toplantıdan ayrıldınız" sayfası gelir ve pencere kapanır. İstemci 2.3.1 toplantıyı Edge'de ayrı bir profille (kamera/mikrofon izni bir kez) uygulama penceresi olarak açar ve sayfa "Toplantı bitti" olunca pencereyi kendisi kapatır.
- Paylaşılan toplantı linkinin önizlemesi (WhatsApp, e-posta) Jitsi yerine "AGFO Toplantı" gösterir.
## 2.14.5 — 2026-12-11
- Toplantı sayfasında Jitsi markası kaldırıldı: uygulama adı "AGFO Toplantı", Jitsi filigranı/logosu, "uygulamayı indir" tanıtımı, karşılama sayfası ve dış bağlantılar (gravatar, giphy) kapalı; sekme başlığı ve simge AGFO. Dosyalar: app/meet/ (kurulumda Jitsi web ayar klasörüne yazılır, değiştiyse web kapsayıcısı yeniden başlar).
## 2.14.4 — 2026-12-11
- Toplantı ve Görüntülü ara görünmüyordu: Jitsi hazır işareti hub'ın (agfo-remote kullanıcısı) okuyamadığı config klasöründeydi. İşaret gate klasörüne taşındı.
## 2.14.3 — 2026-12-11
- Kurulum: hub, Jitsi bölümünden önce yeniden başladığı için programlar Toplantı ve Görüntülü ara düğmelerini görmüyordu (meet-ok kurulum başında siliniyordu). Artık yalnızca Jitsi çalışmıyorsa silinir; ilk kez hazır olduğunda hub yeniden başlatılır.
## 2.14.2 — 2026-12-11
- Jitsi: alt alan adının sertifikası Let's Encrypt değilse (CyberPanel ilk denemede kendinden imzalı koyabiliyor) kurulum yeniden ister. Doğrulandı: https://meet.agfo.net.tr açılıyor, JWT ile giren toplantı sahibi oluyor, linkle gelen misafir toplantı sahibini bekliyor.
## 2.14.1 — 2026-12-11
- Jitsi kurulumu: veri klasörleri kapsayıcı kullanıcısına (uid 1000) verilir; jicofo/jvb iç portları 18142/18143 (8888 ve 8080 sunucuda doluydu); prosody hazır olmadan diğerleri başlamazsa "up" yeniden denenir.
## 2.14.0 — 2026-12-11
- İstemci 2.3.0: görüntülü arama (bilgisayar sayfasında "Görüntülü ara", listede ve sağ tık menüsünde); karşı tarafta sağ altta "… arıyor · Katıl / Reddet" (40 sn). Sol menüde "Toplantı": toplantı başlat, misafir linkini kopyala, bilgisayarları davet et ("… sizi toplantıya çağırıyor · Katıl"). Görüşme Edge uygulama penceresinde (yoksa varsayılan tarayıcıda) açılır.
- Kurulum: Jitsi bölümünde yeni açılan alt alan adı DNS'te henüz çözülmezken kurulum duruyordu (pipefail) — düzeltildi.
## 2.13.0 — 2026-12-11
- Jitsi Meet (sesli/görüntülü görüşme ve toplantı) sunucu tarafı: meet.agfo.net.tr alt alan adı (CyberPanel + PowerDNS + Let's Encrypt), Docker ile docker-jitsi-meet stable-11509-2, web yalnızca 127.0.0.1:18140, medya UDP 10000 (firewalld). Toplantıyı yalnızca AGFO Remote kullanıcıları açar (JWT); misafir link ile katılır, bekleme odası açık.
- Hub: "call", "callreply", "meet", "meetinvite" iletileri; welcome'da meet bayrağı.
- Kaldırma: kapsayıcılar ve imajlar, veri, vekil bloğu, alt alan adı (kurulum açtıysa), UDP 10000, Docker (kurulum kurduysa ve başka kapsayıcı yoksa).
## 2.12.0 — 2026-12-11
- Aynı ağda doğrudan bağlantı (istemci 2.2.0): ekran sahibi oturum başında yerel bir port açar, adreslerini ve oturuma özel anahtarı sunucu üzerinden bildirir; izleyici doğrudan bağlanabilirse ekran kareleri, fare/klavye ve kare onayları bu yoldan gider (AES-256 + HMAC-SHA256). Bağlanamazsa ya da bağlantı koparsa sunucu yolu sürer. Üst çubukta "Yerel ağ" / "Sunucu üzerinden" görünür.
- Not: Windows güvenlik duvarı ekran sahibinde ilk seferde izin sorabilir; izin verilmezse sunucu yolu kullanılır.
## 2.11.0 — 2026-12-11
- Güvenilir bilgisayarlar (istemci 2.1.0): bilgisayar sayfasında "Güvenilir bilgisayar" anahtarı — açıksa o bilgisayar bu bilgisayara izin sormadan bağlanır (ekran, dosyalar, komut satırı). İzin şeridinde "Her zaman izin ver". Liste yalnızca o bilgisayarda tutulur (guvenilir.json); bilgi çubuğu yine görünür.
- Bilgisayar kimliği: her istemci gizli bir anahtar üretir (cihaz.json), hub ilk geleni kaydeder; aynı kimlikle başka cihaz bağlanamaz. Güvenilir bağlantı yalnızca kimliğini kanıtlamış bilgisayara açılır. Panelden "Sil" kaydı (ve anahtarı) sıfırlar.
## 2.10.2 — 2026-12-11
- İstemci 2.0.3: kalıcı PowerShell oturumu açılmıyordu (Invoke ve Invoke<T> aynı ad, yansımada belirsiz eşleşme) — düzeltildi; 2.0.2'de eski tek komut kipine düşüyordu.
- Read-Host ve Pause beklemez: soru ekrana yazılır, boş cevapla devam edilir.
## 2.10.1 — 2026-12-11
- İstemci 2.0.2: komut satırı kalıcı PowerShell oturumunda çalışır (Windows PowerShell 5.1, program içinde) — değişkenler, fonksiyonlar ve klasör komutlar arasında korunur; tüm çıktı akışları (Write-Host dahil) görünür. Oturum açılamazsa eski tek komut kipine döner.
- Komut kutusu çok satırlı: betik yapıştırılabilir; Enter çalıştırır, Shift+Enter yeni satır.
## 2.10.0 — 2026-12-11
- İstemci 2.0.1: uzak ekran sayfasında Dosyalar ve PowerShell düğmeleri — ekranın sağında panel açılır, ayrıca izin istenmez (ekran oturumunun içinde çalışır). Karşı taraftaki bilgi çubuğu kullanılanı yazar ("· dosyalar", "· komut satırı").
- Ortak pano (üst çubukta "Pano" anahtarı, varsayılan açık, bu bilgisayarda hatırlanır): kopyalanan metin iki yönde anında geçer; uzak bilgisayarda kopyalanan dosya/klasör buraya aktarılıp panoya konur; buradaki dosyalar uzak ekranda Ctrl+V ile önce aktarılır, gelince yapıştırılır. Sınır 200 MB.
- Hub: ekran oturumunda dosya/komut iletileri de geçer (yan panel ve pano dosyaları için).
## 2.9.0 — 2026-12-11
- İstemci 2.0.0: yeni arayüz (WPF), AGFO Domain Center görünümü — lacivert-mor yan menü, turuncu-pembe vurgu, renkli durum kartları, beyaz kartlar, kendi pencere çubuğu ve program simgesi.
- Bilgisayarlar listesinde her satırda işlem simgeleri; bilgisayar sayfasında büyük işlem kutucukları; mesajlar baloncuk görünümünde, sohbet listesinde son mesaj ve okunmamış sayısı.
- Dosyalar ve komut satırı sayfaları yeni görünümde (komut satırı koyu terminal); bildirim kutusu yeni görünümde.
- Uzak ekran: üst çubukta Hız / Dengeli / Kalite seçimi (bu bilgisayarda hatırlanır), Kontrol anahtarı, Tam ekran, Bitir. Ekran paylaşan taraf seçime göre çözünürlük, JPEG kalitesi ve kare aralığını değiştirir.
- Daha hızlı tepki: Nagle kapalı (fare/klavye iletileri beklemeden gider), fare hareketi 15 ms aralıkla.
- Yeni arayüz açılamazsa klasik pencere açılır (klasik.txt); sonraki güncellemede yeniden denenir.
- Ara sürüm 1.8.2: 1.8.x programlar önce bu sürüme geçer (yeni arayüzü derleyebilen güncelleyici), ardından 2.0.0'a. Sunucu "r=2" göndermeyen eski programlara ara sürümü verir.
- kur.bat ve güncelleyici WPF kütüphanelerini de bağlar.
## 2.8.1 — 2026-12-11
- İstemci 1.8.1: bildirim kutusu yanıttan sonra kendiliğinden kapanır (odak yanıt kutusunda kaldığı için açık kalıyordu); yalnızca fare üstündeyken ya da yazı varken açık kalır.
## 2.8.0 — 2026-12-11
- İstemci 1.8.0: gelen mesajda sağ alt köşede bildirim kutusu — gönderen, mesaj, yanıt kutusu + Gönder, Aç (sohbete gider). Odak çalmaz; üzerine gelince/yazarken açık kalır, ~15 sn sonra kapanır. O sohbet açık ve pencere öndeyse gösterilmez. Gelen dosya bildirimi de aynı kutuda.
## 2.7.4 — 2026-12-11
- Matrix ilk kullanıcısı bekleyerek açılır (anahtar servis açıldıktan ~2 sn sonra yazılır ve her başlatmada yenilenir; en çok 10 deneme).
- Doğrulandı (netcup, Continuwuity 26.11.1): hesap açma, alias'lı özel oda, davet/katılma, gönderme, eşitleme, transaction_id yankısı, geçmiş, Türkçe karakter.
## 2.7.3 — 2026-12-11
- Matrix ilk kullanıcı anahtarı renk kodları temizlenerek okunur (Continuwuity anahtarı ANSI renk kodları arasında yazıyor; her yeniden başlatmada yenisi üretilir, en sonuncusu kullanılır).
## 2.7.2 — 2026-12-11
- Matrix ilk kullanıcı anahtarı doğru okunur ("using the registration token …"); 2.7.1 "token you set" cümlesindeki "you" kelimesini alıyordu.
- Yönetici hesabı açılamazsa kurulum durmaz (uyarı verir; mesajlar hub üzerinden çalışır).
## 2.7.1 — 2026-12-11
- Matrix: Continuwuity'nin ilk kullanıcısı (sunucu yöneticisi "agfo") kurulumda, ilk açılış anahtarı journal'dan okunarak açılır; bu yapılmadan ayardaki kayıt anahtarı çalışmıyordu (bilgisayar hesapları "Invalid registration token" ile açılamıyordu). Bilgiler config/matrix-admin.json (0600).
- Paket kurulumu girdisiz (</dev/null, confold): betik arka planda/terminalde durmaz.
## 2.7.0 — 2026-12-11
- Mesajlaşma Matrix'e taşındı: Continuwuity (resmi Debian deposundan) yalnızca 127.0.0.1:18133'te; dışarıya https://remote.agfo.net.tr/_matrix. Federasyon kapalı, kayıt yalnızca kayıt anahtarıyla.
- Hub her bilgisayar için @m<kimlik>:remote.agfo.net.tr hesabını kendisi açar, erişim anahtarını istemciye verir (şifre HMAC ile türetilir; kimse şifre girmez).
- İstemci 1.7.0: mesajlar sunucuda kalıcı; çevrimdışı bilgisayara giden mesaj açılınca ulaşır; geçmiş sunucudan yüklenir; iki bilgisayar arası tek özel oda (#dm_<a>_<b>). Matrix yoksa mesajlar hub üzerinden gider.
- Kaldırma: Matrix servisi, verisi (/var/lib/agfo-remote-matrix), bu kurulumun eklediği paket ve depo manifeste göre silinir.
## 2.6.0 — 2026-12-11
- İstemci 1.6.0: bağlı bilgisayarlar sol menüde "Bilgisayarlar" altında; tıklayınca sağda bilgisayar sayfası (Ekranı gör, Dosyalara eriş, Komut satırı, Mesaj gönder, Dosya gönder); sağ tıkla aynı işlemler.
- Sabit indirme linki: /k/<ekip anahtarı>/paket.zip her zaman sunucudaki en güncel programı verir; panelde her anahtarın yanında "Link" (kopyala).
## 2.5.1 — 2026-12-11
- İstemci 1.5.1: 2 dakikadır hareketsiz aktarım güncellemeyi engellemez (1.4.0'da takılı kalan aktarım otomatik güncellemeyi sürekli erteliyordu).
- Güncelleme beklerken durum çubuğunda neden yazar; güncelleme kararları ve hataları %LOCALAPPDATA%\AGFO Remote\agfo-remote.log dosyasına yazılır.
## 2.5.0 — 2026-12-11
- İstemci 1.5.0: tek pencere, TeamViewer benzeri yerleşim — üst çubuk, sol menü (Uzaktan Bağlantı, Bilgisayarlar, Mesajlar, açık oturum), durum çubuğu (bağlantı + sürüm).
- Uzaktan Bağlantı: Bu Bilgisayar kartı (ad yerinde değiştirilir), Gözetimsiz Erişim, Uzak Bilgisayara Bağlan (tür + bilgisayar + Bağlan), Hızlı İşlemler.
- Ekran, dosyalar, komut satırı ve mesajlar pencere içinde; izin isteği ayrı pencere yerine üst şerit; ekranda Tam ekran.
- Komut satırı düzeltmesi: her komut kendi PowerShell işleminde (-EncodedCommand) çalışır, klasör korunur, Durdur ile kesilir (sürekli açık PowerShell + stdin Windows'ta komutları bekletiyordu).
- Bitir çubuğu gösterilirken odak almaz.
## 2.4.0 — 2026-12-11
- İstemci 1.4.0: "Bağlan" menüsü (ve sağ tık) — Ekranı gör, Mesaj, Dosya gönder, Dosyalara eriş, Komut satırı.
- Mesaj ve dosya gönderme izinsiz; gelen dosyalar İndirilenler\AGFO Remote'a iner (48 KB parçalar, 8 parça pencere, parça yerine yazılır).
- Dosyalara erişim (klasör gezme, indirme, yükleme, yeni klasör) ve komut satırı (PowerShell, kullanıcının yetkisiyle) karşı taraf izin verince açılır; karşı tarafta "Bitir" çubuğu gösterilir.
- Hub: oturum türü (screen/files/shell), op/opr aktarımı yalnızca oturumdaki iki bilgisayar arasında; msg ve fx oturumsuz.
## 2.3.0 — 2026-12-11
- Tek menü bağlantısı (CyberPanel + Domain Center): AGFO Remote paneli — Uygulama (anahtarlar, paket indir), Bilgisayarlar, doğrulama/e-posta; MeshCentral düğmesi.
- Kişi linkleri yerine ekip anahtarları: herkes aynı paketi kurar; ortak anahtar ya da gruba özel ek anahtarlar. Eski kişi anahtarları geçiş için kabul edilir, panelden kaldırılabilir.
- Her bilgisayar kalıcı kimlik + verdiği adla görünür (Windows kullanıcı ve bilgisayar adı da gösterilir); görülen bilgisayarlar listede kalır, panelden silinir.
- İstemci 1.3.0: ilk açılışta bilgisayar adı sorulur, üst köşeden değiştirilir; ekip anahtarıyla bağlanır.
## 2.2.1 — 2026-12-11
- Hub: bir kişi birden fazla bilgisayardan bağlanabilir (kimlik = kişi + bilgisayar adı). Aynı anahtarlı iki bilgisayarın birbirini sürekli düşürmesi giderildi; listede her bilgisayar ayrı satır, kişi kendi diğer bilgisayarına bağlanabilir.
## 2.2.0 — 2026-12-11
- Otomatik güncelleme: hub yeni istemci sürümünü bildirir; istemci kaynağı /k/<token>/guncelle.json'dan alır, kendi bilgisayarında derler, kendini değiştirip yeniden başlar. Oturum sürerken beklenir.
- İstemci 1.2.0. kur.bat: kısayol satırındaki tırnak hatası düzeltildi.
## 2.1.0 — 2026-12-11
- İstemci 1.1.0: ekran 64×64 parçalara bölünüyor, yalnızca değişen parçalar gönderiliyor (fare hareketi birkaç KB).
- Aynı anda 3 iletiye kadar yolda; sunucu gidiş-dönüşü beklenmiyor.
- İzleyici üst çubuğunda anlık hız: kare/sn ve KB/sn.
## 2.0.0 — 2026-12-11
- **AGFO Remote uygulaması** (kendi istemcimiz, `client/`): C# 5 / .NET Framework 4 WinForms, dış kütüphane yok. Kişi listesi ve çevrimiçi durum, çift tıkla bağlan, karşı tarafta izin penceresi (40 sn sonra kendiliğinden ret), ekran paylaşımı (JPEG, değişince gönderim, onaylı akış), fare/klavye (SendInput), "X ekranınızı görüyor · Bitir" çubuğu, sistem tepsisi, Windows ile başlat.
- Kurulum: kişi linkinden kişiye özel `AGFO-Remote.zip` (kaynak + `kur.bat` + kişisel anahtar). `kur.bat` programı Windows'taki `csc.exe` ile o bilgisayarda derler, `%LOCALAPPDATA%\AGFO Remote` altına kurar, kısayol ve otomatik başlatma ekler. `kaldir.bat` kaldırır.
- **Hub** (`agfo-remote-hub`, iç port 18132): kimlik kişi anahtarı, kişi listesi/çevrimiçi durum, istek → izin, ekran (yalnız ekran sahibinden izleyiciye) ve girdi (yalnız izleyiciden ekran sahibine) aktarımı, oturum kaydı. Dışarıya `wss://remote.agfo.net.tr/hub` (OpenLiteSpeed `websocket /hub`).
- Kişi sayfasında öne "AGFO Remote uygulaması", MeshCentral tek seferlik bağlantı yedek olarak.

## 1.5.0 — 2026-12-11
- Kişiler: Ayarlar ekranından toplu ekleme ("Ad Soyad; e-posta", her satıra bir kişi) ve silme. Her kişiye ayrı MeshCentral grubu (bildirim + gizlilik çubuğu) ve token'lı kişisel link.
- Kişi sayfası (`/k/<token>`): kurulmadan bağlanan program (yalnız "Connect") ve 60 dk geçerli 6 haneli kod. Program geçit üzerinden verilir; MeshCentral giriş anahtarı kişilere gitmez.
- Bağlan ekranı (`/baglan`): kod girilir, kişinin çevrimiçi bilgisayarının masaüstü doğrudan açılır.
- Menüler: CyberPanel "AGFO Remote Bağlan", Domain Center "Remote Bağlan".

## 1.4.2 — 2026-12-11
- Düzeltme: Domain Center içinde WebSocket "invalidorigin" ile kapanıyordu. MeshCentral `allowedOrigin` listesine panel adı ve `remote.agfo.net.tr` eklendi.

## 1.4.1 — 2026-12-11
- Düzeltme: Domain Center içinde "Web soketine bağlanılamıyor". OpenLiteSpeed'in vekil bloğu WebSocket yanıtındaki `Connection: Upgrade` başlığını siliyordu. Artık WebSocket istekleri `websocket /` yönergesiyle geçidin yerel aktarıcısına (127.0.0.1:18131, şifresiz → TLS ile MeshCentral) gider.

## 1.4.0 — 2026-12-11
- AGFO Domain Center içinde açılır: `https://remote.agfo.net.tr` (OpenLiteSpeed vekili; vhost'ta `# agfo-remote-embed:start/end` işaretli blok). `/go` ve `/ayarlar` geçide, geri kalanı MeshCentral'a gider.
- CyberPanel'de `remote.agfo.net.tr` sitesi varsa kurulum onu kendiliğinden kullanır (`AGFO_RMT_EMBED_HOST`, "" kapatır).
- MeshCentral yalnız `https://agfo.net.tr` tarafından çerçevelenebilir (`allowedFramingOrigins`), vekil adresi güvenilir (`trustedProxy`).
- Geçit, vekil arkasında istemci adresini X-Forwarded-For'dan alır ve girişi gelinen adrese yönlendirir.
- Domain Center menü girdisi `/go` yoluyla (çerçeve eşlemesi için).

## 1.3.0 — 2026-12-11
- Doğrulama varsayılan **kapalı**. Yöntem (Kapalı / E-posta kodu / Uygulama), hatırlama süresi, kod adresi ve e-posta hesabı (SMTP) yeni **AGFO Remote Ayarlar** ekranından seçilir; "Test gönder" ile kaydetmeden denenir.
- Ayarlar geçitte (`/ayarlar?t=…`); kayıt `agfo-remote-apply.path` ile root tarafından uygulanır (`app/apply.sh`), MeshCentral yeniden başlatılır, sonuç ekranda görünür.
- Menüler: CyberPanel ve Domain Center'a "AGFO Remote Ayarlar" girdisi.
- AGFO Domain Center teması: Ayarlar ekranı ve MeshCentral ekranları (`meshcentral-web/public/styles/custom.css`); bağlantıların altı çizilmez.
- Ayarlar ekranı agfo.net.tr çerçevesinde açılabilir (`frame-ancestors`).

## 1.2.0 — 2026-12-11
- Uygulama (TOTP) 2FA zorunluluğu kaldırıldı; şifreyle girişte yalnızca e-posta kodu, "hatırla" ile günde bir kez (`twoFactorCookieDurationDays: 1`).
- Kod adresi varsayılan ckara@agfocert.com (`AGFO_RMT_ADMIN_EMAIL`); SMTP varsayılan yerel Postfix 127.0.0.1:25 (`AGFO_RMT_SMTP_*`).
- Kurulum, MeshCentral durmuşken hesabı ayarlar (`app/setuser.js`): e-posta doğrulanmış, e-posta 2FA açık, TOTP ve yedek kodlar kaldırılır. Diğer 2FA türleri kapalı ve kilitli.
- Ajan davet kodları açıldı (cihazı kalıcı kurmadan, süreli davetle bağlama).
- Token'lı menü girişi değişmedi (şifre ve kod sorulmaz).

## 1.1.0 — 2026-12-11
- Token'lı giriş: yeni giriş geçidi (`agfo-remote-gate`, HTTPS 8832). Menü linkindeki sabit token doğrulanır, her tıklamada 60 dakikalık **tek kullanımlık** MeshCentral jetonu üretilip panele yönlendirilir; şifre ve 2FA sorulmaz.
- CyberPanel menüsü geçide gider (yalnızca CyberPanel yöneticisine görünür).
- AGFO Domain Center menüsüne "Remote" girdisi (`/etc/agfo/dc-extra-links.json`, yalnızca bu aracın girdisi; kaldırmada silinir).
- MeshCentral `loginCookieEncryptionKey` kurulumda üretilir ve korunur; geçit 10 hatalı denemede IP'yi 15 dk kilitler.

## 1.0.2 — 2026-12-11
- Düzeltme: ilk yönetici hesabı adımı `timeout: failed to run command 'asuser'` hatasıyla duruyordu (`timeout` shell fonksiyonu çalıştıramaz); komut sırası `asuser timeout …` olarak düzeltildi.

## 1.0.1 — 2026-12-11
- Düzeltme: npm, root'a ait ev dizini yüzünden önbellek yazamıyor ve "MeshCentral sürümü okunamadı" hatasıyla duruyordu. HOME ve npm önbelleği artık agfo-remote'a ait `/opt/agfo-remote/mc` altında (kurulum ve servis).
- Sürüm npm registry'den doğrudan okunur; npm hatası olursa çıktısı gösterilir, `npm install` günlüğü `config/npm-install.log`.

## 1.0.0 — 2026-12-11
- İlk sürüm: MeshCentral 1.3.x tabanlı uzaktan yönetim (Netcup, HTTPS 8831).
- Node.js LTS kendi dizinine kurulur (sistem paketi yok), SHA-256 doğrulanır.
- Giriş anahtarı (MeshCentral `loginKey`): anahtarsız istek 404; CyberPanel menüsü anahtarlı linki yalnızca yöneticiye gösterir.
- Zorunlu 2FA, en az 12 karakter şifre, yeni hesap kaydı kapalı, 60 dk boşta kalma sınırı.
- AGFO markalı Windows ajanı (AGFO Remote Agent), uzak masaüstünde gizlilik çubuğu.
- Günlük sertifika eşitleme, MeshCentral günlük yedeği (14 gün), manifest + izsiz kaldırma.
