# Hetzner imzalayıcı incelemesi — A8

## Kanıt durumu

Bu çalışma ortamından Hetzner'a canlı erişim yapılmadı. Dolayısıyla bu belge Hetzner'da belirli bir dosyanın, seçicinin veya milter bağlantısının görülmüş olduğunu iddia etmez. SPEC v3 A8 için **canlı inceleme henüz kaydedilmedi**. Uygulama bu eksikliği tahminle geçmez: desteklenmiş imzalayıcı kanıtı bulunmadan Hetzner self-hosted planı ve yazma adımı çalışmaz.

Netcup üzerinde aşağıdaki salt okunur çağrı mevcut Tailscale SSH bağlantısından gerçek Hetzner verisini toplar. Kalıcı uzak uygulama kurmaz ve DNS, anahtar, hesap veya servis değiştirmez. Yalnız özel inceleme/bağlantı durum kaydı oluşabilir.

```bash
python3 /opt/agfo-domain-manager/mail_routing.py inspect-hetzner
```

Sonuç Netcup'taki `/var/lib/agfo/domain-manager/mail-hetzner-capabilities.json` dosyasına 0600 izinle yazılır. Planlama aynı incelemeyi otomatik yapar. Çıktı `supported: true` olsa da kullanıcı adına dış alıcıya ileti gönderildiği veya Gmail kabulünün tamamlandığı anlamına gelmez.

## Okunan kanıt

| Alan | Okuma ve koşul |
|---|---|
| Hedef | Sıkı SSH sunucu anahtarı; Tailscale yerel adresi; gerçek ns2 sunucu kimliği ve makine özeti |
| İmzalayıcı | Gerçek OpenDKIM yapılandırması; belirsiz Include/geçersiz veri kümesi varsa durur |
| KeyTable | Mevcut dosya yolu, sahiplik ve güvenli izinler |
| SigningTable | `*@alan` kuralını destekleyen gerçek `refile:` veri kümesi ve dosya |
| Anahtar kökü | Algılanan yol; mevcut alan adı anahtarı kendi mevcut yolunda okunur |
| Soket | OpenDKIM Socket ile Postfix `smtpd_milters` ve `non_smtpd_milters` eşleşmesi |
| Yerel gönderim | Sendmail üzerinden oluşturulan iletinin OpenDKIM'e giden milter yolu; Unix/chroot veya yerel TCP soketi |
| Servis | OpenDKIM etkinliği |
| Araçlar | opendkim-genkey, opendkim-testmsg, openssl, postconf, doveadm, sendmail ve cyberpanel |

Soket/adres ham değerleri public belgeye eklenmez. Özel rapor adresleri gizlenmiş özet ile bağlantı parmak izini taşır. Plan onayından sonra milter veya imzalayıcı yolu değişirse eski plan yazma yapmaz. Geri alma, aynı makine/plan/kaynak kimliği ve satırların önce/sonra sahiplik denetimiyle sınırlıdır; durmuş imzalayıcı tek başına güvenli geri almayı engellemez.

## Canlı incelemeyi tamamlayan kişinin kaydedeceği sonuç

Claude, gerçek sunucu erişimiyle raporun zamanını, imzalayıcı türünü, desteklenen tablo yollarını, araç/servis sonucunu ve yerel gönderim imza yolunun doğrulanıp doğrulanmadığını bu belgenin sonraki inceleme commit'ine eklemelidir. IP, özel anahtar, hesap şifresi, jeton ve site Linux kullanıcısı eklenmez. `agfo.dev` ve `cemalkara.com` için salt okunur seçici/DNS tam anahtar denetimi yapılır; mevcut seçici veya hesap değiştirilmez.

Canlı kabulde Hetzner hesabının kendi genel IPv4 ve mail adıyla oluşan SPF/MX değerleri, ns1/ns2 tam DKIM ve SOA eşleşmesi, gerçek yerel imza ve alıcının SPF/DKIM/DMARC sonucu ayrıca doğrulanır. Domain Manager bunun için Hetzner'a kurulmaz; bütün işler Netcup panelinden açılır.
