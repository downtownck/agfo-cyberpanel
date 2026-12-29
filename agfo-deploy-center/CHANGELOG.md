# Changelog

## 2.21.0 — 2026-12-29

- WordPress girişi yalnız AGFO Remote yüklü bilgisayarlardan açılır: bağlı bilgisayarların IP adresi iki sunucuya kendiliğinden yazılır, bağlantı kesilince 15 dakika sonra silinir.
- Tek bir bilgisayar panelden engellenebilir.

## 2.20.0 — 2026-12-29

- Üyelikler: yönetici gücü veren eklentiler de kişiye açılabilir; açılırken onay istenir.

## 2.19.0 — 2026-12-29

- Üyelikler: kişi, izinli siteler ve her sitede izinli eklentiler tek yerden belirlenir; yerel API `/api/uye`.
- Yetkisi kısılan yönetici tek işlemle eski yetkisine döner. Son yönetici ve site sahibi kısıtlanamaz.

## 2.18.1 — 2026-12-26

- Site yedeği, arşivleme sırasında bir dosya değişince yarıda kalmıyor; önceden veritabanı hiç alınmadan "olmadı" sayılıyordu.

## 2.18.0 — 2026-12-26

- AGFO Panel'in kullandığı yerel API'ye yedekler, WordPress kurulabilecek siteler, şablon, Mesh kurulumu, arşiv ve ZIP yükleme eklendi.
- "WP kur" listesi başka bir uygulama çalıştıran siteleri (Domain Center, AGFO Panel gibi) göstermez; oraya WordPress kurmak uygulamayı arşive taşırdı.

## 2.17.0 — 2026-12-26

- `agfo-deploy access tailscale --deny <sunucu adresleri>`: panel yalnız kişisel Tailscale cihazlarından açılır; diğerleri "Not Found" görür. `agfo-deploy access all` geri açar.
- Görünüm Domain Center ile aynı.

## 2.16.0 — 2026-12-26

- Hetzner istekleri hızlandı: bağlantı 5 dakika açık kalır, ajan dosyası değişmedikçe yeniden gönderilmez.
- Snippet listesi eklenti durumunu ayrı WP-CLI çalıştırmadan okur.

## 2.15.0 — 2026-12-26

- Kurtarma listesi son bilinen durumu hemen verir, siteleri arkada kontrol eder; `refresh=1` yeni kontrol başlatır, `wait=1` bitmesini bekler.
- Site ayarları tek PHP açılışıyla okunur (önceden her ayar için ayrı WP-CLI çalışıyordu).
- Hata kaydı ve eklenti listesi, istenirse ana sayfa beklenmeden gelir (`probe=0`).

## 2.14.1 — 2026-12-26

- Başka bir iş sürerken reddedilen iş kayıtta "çalışıyor" olarak kalmaz.

## 2.14.0 — 2026-12-26

- İşler kaç adımdan kaçında olduklarını ve o an hangi sitede çalıştıklarını yazar; AGFO Panel bunu ilerleme çubuğunda gösterir.

## 2.13.1 — 2026-12-26

- Lisanslı site en yeni sürümdeyse Code Snippets Pro dosyaları o siteden alınır.

## 2.13.0 — 2026-12-26

- Diğer firmaların eklenti ve temaları için yeni sürümler her gün kaynağından (WordPress.org) okunur; güncelleme yalnız istenince yapılır.
- Code Snippets Pro'nun yeni sürümü lisanslı site üzerinden okunur ve indirilir.
- Aynı klasör adını taşıyan ücretli ve ücretsiz sürümler birbirinin üzerine yazılmaz.
- PHP ya da WordPress sürümü yetmeyen siteler güncellenmez.

## 2.12.0 — 2026-12-26

- Birden çok eklenti ve tema tek işte güncellenir; her birinin sürümü ve siteleri ayrı verilir.
- Yalnız deneme sitelerinde bulunan yeni sürümler "denemede" olarak işaretlenir.
- Mesh'in kendiliğinden güncellemesi bütün sitelerde tek yerden kapatılır, açılır ve günlük taramada denetlenir.

## 2.11.0 — 2026-12-26

- Snippet kütüphanesi: kodlar sunucuda tutulur, AGFO Panel'den aranır ve siteye gönderilir. Kütüphane ve arşiv rafları ayrıdır.

## 2.10.1 — 2026-12-26

- Snippet değişiklik saati UTC olarak verilir; panel Türkiye saatine çevirir.

## 2.10.0 — 2026-12-26

- Snippet Editor kodları AGFO Panel'den düzenlenir ve siteye gönderilir. Kod siteye yazılmadan önce sitenin PHP sürümüyle denetlenir; site hata verirse eski hâli geri konur.
- Snippet API'si yalnız yerel bağlantıda (AGFO Panel) açıktır.

## 2.9.0 — 2026-12-26

- Her eklenti için canlı site ile geliştirme sitesi ayrı ayrı seçilir ve kaydedilir.

## 2.8.0 — 2026-12-26

- Eklentiler için ana site: öneri listesi, seçim ve kayıt (AGFO Panel "Ana siteler" ekranı).

## 2.7.0 — 2026-12-26

- AGFO Panel eklenti ekranları için yerel API: sürümler, dağıtım, toplu kaldırma, yedekten dönme, onay.
- Kaldırılan eklentiler site bazında listelenir ve geri yüklenir; geri yüklenen sürüm envantere işlenir.
- Yedekten dönüş siteyi bozarsa önceki duruma dönülür.
- Toplu temizlikte etkin eklenti kaldırılmaz (son taramadan sonra açılmış olsa da).
- Her eklentinin sitelerdeki en yeni sürümü ve geride kalan siteler hesaplanır; elle seçilip sorunsuz dağıtılan sürüm onaylı sayılır.
- Servis yeniden başlayınca yarım kalan işler "olmadı" olarak kapanır.
- Eklenti listesi hızlandırıldı (arşiv dizini satır başına yeniden okunmuyor).

## 2.6.2 — 2026-12-26

- Çökme koruması kurulamazsa gerçek sebep ekranda görünür.

## 2.6.1 — 2026-12-26

- Kurtarma: kapalı eklentiler listesi. Eklenti açılınca site hata verirse eklenti yeniden kapatılır.
- Kurtarma: çökme koruması (Mesh Fail-Safe yükleyicisi) tek işlemle kurulur; `fail-safe.php` adı da tanınır.

## 2.6.0 — 2026-12-26

- Güvenlik motoru: iki sunucudaki her WordPress sitesinde yönetici korumasının (mu-plugin) durumu; kur, güncelle, aç, kapat, kaldır. Kurulum site kullanıcısıyla yapılır, site hata verirse geri alınır. Koruma dosyası depoda yoktur, `/var/lib/agfo/deploy-center/guard/` altında durur.
- WP kur → Şablon: koruma yeni siteye de kurulur.
- AGFO Panel (Filament) için yalnız 127.0.0.1:18829 üzerinde anahtarlı yerel API; yalnız listelenen yollar açıktır.
- Kurtarma: erken çökme yükleyicisi bilgisi eklendi.
- Düzeltildi: "24 sa hata" eski hataları da sayıyordu; artık satırın kendi saatine bakılır.
- Kurulum 8829 portunu artık kendiliğinden dışarıya açmaz (`AGFO_DC_OPEN_PORT=1` ile açılır).
- Eklenti taraması ve site sağlığı günde bir kez kendiliğinden yenilenir.

## 2.5.2 — 2026-12-10

- Panel kilitlenmesi düzeltildi: sessiz kalan tek bir bağlantı TLS el sıkışmasında bütün paneli durdurabiliyordu. El sıkışma artık bağlantının kendi iş parçacığında, 10 sn sınırla yapılır.

## 2.5.1 — 2026-12-03

- Mesh durum okuması düzeltildi (PHP ifadesinde fazla parantez; ağa bağlı siteler bulunamıyordu).

## 2.5.0 — 2026-12-03

- Şablona "Mesh ve Fail-Safe" parçası eklendi (varsayılan seçili): arşivdeki onaylı AGFO Update Mesh kurulur, ağ ayarları (hub, ağ anahtarı, güvenilen siteler) aynı sunucudaki bir Mesh üyesinden sunucu içinde kopyalanır (anahtar hiçbir çıktıya yazılmaz), eklenti etkinleştirilir, Fail-Safe açılır ve mu-plugin yükleyicisi kurulur. Site hub'ın (agfo.app) güvenilen listesine alıcı olarak eklenir (itme/yönetim kapalı). Mesh sonrası site hata verirse Mesh kapatılır.
- Kurtarma sekmesi: "koruma yok" satırlarında Mesh kur düğmesi (aynı adımlar, şablonsuz).

## 2.4.0 — 2026-12-03

- Kurtarma sekmesi: iki sunucudaki tüm WordPress sitelerinin durumu (açılmıyor, kurtarma modu, son 24 saat hataları). Site ayrıntısında son hata, Fail-Safe şüphelileri, son etkinleştirilen eklenti, etkin eklentiler, günlük.
- İşlemler: eklenti kapat/aç, şüphelileri kapat, son etkinleştirileni kapat, tüm eklentileri kapat (liste yedeklenir) / geri aç, varsayılan temaya geç, kurtarma modunu temizle. wp-cli eklentisiz ve temasız çalışır; site çökmüşken de işler. Mesh Fail-Safe ile aynı seçenekler kullanılır (agfo_failsafe_*), iki taraf birbirinin yaptığını görür. Her işlem failsafe-recovery.log'a ve denetim kaydına yazılır.

## 2.3.1 — 2026-12-03

- Şablon listesi canlı: iki sunucudaki WordPress siteleri her açılışta okunur (yeni kurulan site hemen görünür; önceden son taramanın listesi kullanılıyordu). Hedef sunucu isteğe eklenir.
- Şablon bölümü WP kur sekmesinin en üstünde.

## 2.3.0 — 2026-12-03

- WP kur → Şablon: agfo.site'ın teması (tema ayarlarıyla), sayfaları ve etkin eklentileri seçilen WordPress sitesine uygulanır. Aynı adlı tema/eklentiler önce yedeklenir; eklentiler tek tek etkinleştirilir, siteyi bozan kapatılır; sayfalar WordPress Importer ile eklenir, ana sayfa ayarı taşınır. Onay için alan adı yazılır. Netcup hedefinde agfo-safeguard atlanır. Şablon site `config.json` → `template_site` ile değişir.

## 2.2.1 — 2026-12-03

- WP kur ve Yedekler tabloları dar ekranda (Domain Center içinde) satır kartlarına dönüşür; yatay kaydırma çubuğu çıkmaz.

## 2.2.0 — 2026-12-03

- Ad: AGFO WP Control Center (eski Site Center).
- Araçlar bölümü kaldırıldı (araçlar Domain Center menüsünde).
- WP kur: iki sunucuda WordPress'siz siteler; Domain Center'ın WordPress kurulum ekranını açar (plan, arşiv, giriş bilgisi orada).
- Yedekler: AGFO WordPress Backup motoru (`agfo-wpbackupctl`) iki sunucuda; site başına yedek al, yedekleri gör, geri yükle (RESTORE onayı, öncesinde otomatik yedek), canlı günlük. Motor netcup'a da kurulur; Hetzner'daki mevcut motora dokunulmaz.

## 2.1.0
- AGFO Domain Center içinde açılır: `panel-config.json` → `"frame_ancestors": ["https://agfo.net.tr"]` verilen paneller Site Center'ı çerçevede gösterebilir (liste boşsa eskisi gibi tamamen kapalı, X-Frame-Options DENY).
- Çerçeve içinde (ya da `?embed=1`) sol menü ekranın üstüne yatay dizilir.
- Kendi alan adıyla yayın: https://sites.agfo.net.tr (OpenLiteSpeed vekili → 127.0.0.1:8829). Vekil arkasında istemci adresi X-Forwarded-For'un son değerinden alınır (yalnız sunucunun kendisinden gelen isteklerde).

## 2.0.0
- Ad: AGFO Site Center (klasör ve servis adları değişmedi).
- Siteler: iki sunucudaki tüm WordPress siteleri için sağlık kartları — HTTP, yanıt süresi, SSL kalan gün, WordPress ve PHP sürümü, disk, son 24 saatteki fatal hatalar; sorunlu olanlar üstte.
- Araçlar: iki sunucudaki AGFO araçları tek ekranda, sunucu başına tek tıkla giriş (menü jetonlarıyla).
- Ajan 2.0.0: tools ve health eylemleri.

## 1.3.0
- Hata olunca durmaz: başarısız site/öğe atlanır, işlem sonrakilerle sürer; iş "Hatalı bitti" olarak kapanır. Tek istisna: önce denenen sitede (agfo.dev) hata alan öğenin diğer sitelerine gidilmez.
- Arşiv: hiçbir sitede kurulu olmayanlar otomatik Arşiv'e düşer; satırdan ya da toplu "Arşivle" ve Arşiv görünümünde "Arşivden çıkar". Dosyalar ve geçmiş korunur.

## 1.2.2
- Toplu kaldırmada hiçbir sitede kurulu olmayan öğeler atlanır ve pencerede belirtilir; hepsi kurulu değilse pencere açılmaz.
- "Kurulu değil" filtresi: yalnız arşivde duran öğeler.

## 1.2.1
- Panel: satır seçim kutusu ile seçili satır aynı sınıfı kullanıyordu, seçim sayılmıyordu; düzeltildi. Boş seçimde toplu pencere açılmaz.

## 1.2.0
- Toplu işlem: satır kutucukları, "Tümü" seçimi, alt çubukta Dağıt / Kaldır / Temizle. Toplu dağıtım her öğenin son onaylı sürümünü kurulu sitelere götürür; toplu kaldırma seçilen sitelerde, öğenin kurulu olduğu yerlerde çalışır. İlk hatada durur.
- Dağıtım ve kaldırma pencerelerinde "Yedek al" seçeneği (varsayılan açık, kapatılabilir).

## 1.1.3
- Panel: oturum sona erince açık pencere kapanır ve giriş ekranı "Oturum sona erdi" ile gelir (önceden "auth" bildirimi pencerenin altında kalıyordu).

## 1.1.2
- Panel: oturum düşünce giriş kutusu ile panel üst üste görünüyordu (`hidden` CSS ile eziliyordu); düzeltildi.
- Oturumlar servis yeniden başlatılınca korunur (sessions.json, 0600).

## 1.1.1
- Aktif tema ve aktif eklenti bilgisi wp-cli olmayan sunucuda da okunur (WordPress SHORTINIT); kaldırmada pasifleştirme/geri etkinleştirme wp-cli yoksa doğrudan seçenek üzerinden yapılır.

## 1.1.0
- Temalar: tarama, git + ZIP arşiv, dağıtım, yedek ve geri alma eklentilerle aynı akışta (`--theme`). Aktif tema işaretlenir.
- Kaldırma: seçilen sitelerden eklenti/tema kaldırma (önce yedek, eklenti pasifleştirilir, veritabanı korunur, sağlık kontrolü başarısızsa geri konur). Aktif tema ve ana teması kaldırılamaz.
- Üçüncü taraf ayrımı (yazar/slug), aktif eklenti bilgisi.
- Yeni panel: kenar menü, özet kartları, filtreler (güncel değil, farklı içerik, üçüncü taraf, AGFO), dağıtım/kaldırma pencereleri, sürükle-bırak yükleme.
- Aynı sürüm numarası farklı içerik ayrı gösterilir, otomatik hedeflenmez.

## 1.0.0
- İlk sürüm: envanter, git + ZIP arşiv, kapsamlı dağıtım (önce agfo.dev), otomatik geri alma, panel (8829), CLI.
