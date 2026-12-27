# agfo-mail-kilit 1.0.0

PHP `mail()` yalnız `/etc/postfix/agfo_izinli_alici` listesindeki adreslere gönderir;
başka alıcıda `mail()` false döner ve deneme mail kaydına `agfo-sendmail: REDDEDILDI` olarak yazılır.
SMTP hesabıyla gönderen siteler etkilenmez.

- `agfo-sendmail` -> `/usr/local/bin/agfo-sendmail` (0755)
- PHP: `sendmail_path = "/usr/local/bin/agfo-sendmail -t -i"`
- Liste `adres OK` satırlarından oluşur; değişince `postmap hash:/etc/postfix/agfo_izinli_alici`
