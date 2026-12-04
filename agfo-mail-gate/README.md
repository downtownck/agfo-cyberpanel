# AGFO Mail Gate

Purelymail API anahtarı tüm hesabı (bütün alan adları, faturalama) yönetebilir. Mail Gate bu anahtarı sunucuda saklar ve WordPress sitelerine yalnızca kendilerine tanımlı alan adlarında işlem izni verir.

| | |
|---|---|
| Sunucu | Hetzner (agfo.app) — Netcup'ta da çalışır |
| Port | yalnız `127.0.0.1:18127` (dış port yok, Hetzner Firewall değişikliği gerekmez) |
| Servis kullanıcısı | `agfo-mailgate` |
| Ayar | `/var/lib/agfo/mail-gate/config.json` (0600) |
| Denetim | `/var/lib/agfo/mail-gate/audit.log` |
| Menü | Web arayüzü yok; yönetim ilgili sitenin WordPress panelindeki **E-posta Hesapları** ekranından yapılır |

## Kurulum
Package Runner ile ZIP'i yükleyin ya da:
```bash
bash install.sh
agfo-mail-gate token-set                                   # anahtar görünmez girilir, doğrulanır
agfo-mail-gate client-add gcts.com.tr --domains gcts.com.tr --protect ekara@gcts.com.tr
```
Tüm alan adları için: `agfo-mail-gate client-add panel --all-domains --key-file /root/panel.key`.

`client-add` istemci anahtarını bir kez yazdırır (ya da `--key-file` ile dosyaya yazar); WordPress eklentisine (Mail Gate Client) girilir.

## API (yalnız yerel)
`POST /v1/<işlem>`, başlık `X-Mail-Gate-Key`, isteğe bağlı `X-Mail-Gate-Actor`.

| İşlem | Gövde |
|---|---|
| domains | `{}` |
| domain_status / recheck | `{"domain":"gcts.com.tr"}` |
| ownership_code | `{}` (tüm alan adları) |
| add_domain | `{"domain":"yeni.com"}` (tüm alan adları) |
| rules | `{"domain":"gcts.com.tr"}` |
| rule_create | `{"domain":"…","matchUser":"info","targets":["ekara@gcts.com.tr"],"prefix":false,"catchall":false}` |
| rule_delete | `{"domain":"…","id":123}` |
| list | `{}` |
| create | `{"local":"ali","domain":"gcts.com.tr","password":"…"}` |
| delete | `{"address":"ali@gcts.com.tr"}` |
| password | `{"address":"ali@gcts.com.tr","password":"…"}` |

İstemcinin alan adı dışındaki her istek 403 döner. Şifre en az 10 karakter.

## Kaldırma
```bash
bash /opt/agfo-mail-gate/uninstall.sh                 # tam kaldırma
AGFO_KEEP_CONFIG=1 bash /opt/agfo-mail-gate/uninstall.sh
```
