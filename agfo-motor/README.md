# AGFO Motor

CyberPanel olmayan sunucuda site işlemleri: listeleme, açma, silme (önce yedek), WordPress kurulumu. OpenLiteSpeed, lsphp, MariaDB ve WP-CLI kullanır; yalnız Python standart kütüphanesi.

Panelin ekranlarıyla Domain Manager'ın dilinde konuşur, yalnız `127.0.0.1` dinler. Aynı işler komut satırından da yapılır: `agfo-motor list | create | delete | show | php | ssl`.

- **PHP:** site başına sürüm; site yeni sürümle açılmazsa eskisi geri konur. Yeniden başlatma yalnız o sitenin PHP'sini etkiler.
- **SSL:** alan adını kapsayan hazır sertifika varsa onu kullanır, yoksa Let's Encrypt'ten HTTP doğrulamasıyla alır (`/var/www/agfo-acme`). Alan adı sunucuya yönelmiyorsa istek yapılmaz. Yenileme `certbot.timer` ile.
- **Veritabanı:** siteye ek veritabanı, şifre yenileme, indirme, silme (önce yedek). WordPress'in kendi veritabanı değiştirilmez.

- **Mail:** Postfix, Dovecot, Rspamd (spam denetimi, DKIM). Bir kez `agfo-motor mail-setup <mail sunucusu adı>`; adın sertifikası önceden alınmış olmalı. Alan adları, adresler ve yönlendirmeler `/var/lib/agfo/mail.json` içinde (şifreler bcrypt özeti); ayar dosyaları buradan üretilir. Dışarıya gönderim başlangıçta kapalıdır. Portlar bir vekilden geçirilecekse istemcinin gerçek adresi korunmalı; yoksa Postfix herkesi yerel sayar.
- **Webmail:** `agfo-motor webmail-setup <ad>` SnappyMail'i korunan bir site olarak kurar; panelden tek kullanımlık bağlantıyla girilir. Ana giriş anahtarı yalnız aynı makineden geçerlidir.

- Ayar: `/etc/agfo/motor.json` (`token`, `port`, `preview_suffix`, `preview_port`), 0600.
- Kayıt: `/var/lib/agfo/sites/<alan adı>.json`. Kaydı olmayan ya da `protected` işaretli siteye dokunulmaz.
- Silinen sitenin yedeği: `/var/lib/agfo/site-archives/<alan adı>/`.

## Mail kapısı (`kapi/`)

Motor bir kutunun içindeyse DNS, gelen 25 ve çıkış izni ana makinededir. `agfo-mail-kapi` ana makinede çalışır; kutu ona yalnız `/var/lib/agfo/mail-kapi.sock` üzerinden ulaşır, ağ portu açmaz. Yalnız `/etc/agfo/mail-kapi.json` içindeki alan adlarının mail kayıtlarını değiştirir, önce bölgenin yedeğini alır. Kapı yoksa motor sunucunun doğrudan internette olduğunu varsayar.
