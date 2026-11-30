# Domain Manager yedek kapsamı — SPEC v3 A3

Backrest planı Claude tarafından gerçek sunucuda düzenlenir. Bu paket planı değiştirmez; canlı yedek alındığını veya geri yüklemenin denendiğini iddia etmez.

| Sunucu | Yol | İçerik |
|---|---|---|
| Netcup | `/opt/agfo-domain-manager` | Kurulu kaynak, menü modülleri ve değişkenli/mail şablonları |
| Netcup | `/var/lib/agfo/domain-manager` | Özel ayarlar, kuyruk, geçmiş, DNS snapshot, sahiplik kaydı, uzak kartlar ve sürüm arşivi |
| Netcup | `/var/lib/agfo/installed/agfo-domain-manager.json` | Yönetilen kurulum manifesti |
| Netcup | `/var/lib/agfo/server.json` | Paylaşılan sunucu kimliği |
| Hetzner | `/var/lib/agfo/domain-manager/ssh-mail` | Uzak iş makbuzları, devam/geri alma verisi, ayarlar, mail kayıtları ve henüz teslim edilmemiş hesap bilgisi |
| Her ilgili mail sunucusu | Gerçek KeyTable/SigningTable yolları ve anahtar dizinleri | Mevcut imzalayıcı düzeni ve özel DKIM anahtarları |

Mevcut `/etc`, `/root` ve PowerDNS MySQL dökümü yedekleri korunur; bunların kapsamı gerçek plandan okunarak doğrulanır. Özel dosyalar yedekte de yetkisiz erişime açılmaz. Yedek kopyasının varlığı tek başına geri yükleme kanıtı değildir.

Geri yükleme sırasında uygulama/sürüm manifesti ile özel iş kayıtları birlikte geri getirilir. Eski kaynağa ait yarım iş yeni kodla körlemesine sürdürülmez; kaynak ve plan kimlikleri yeniden incelenir. Hetzner'a uygulama/servis kurulmaz. SSH sunucu anahtarı veya makine kimliği değişmişse merkez bağlantısı ayrıca doğrulanır. Geri yüklenen kuyruk ve uzak makbuzlar aynı iş kimliklerini korumalıdır; aksi halde yeni anahtar/hesap işlemi başlatılmaz.
