# AGFO DNS

PowerDNS bölgelerini düzenlemek için [Poweradmin](https://github.com/poweradmin/poweradmin) (4.4 LTS) ve önünde AGFO paneli (TLS, menü jetonu, IP kilidi, kaba kuvvet kilidi). Port 8827.

- DNS kayıtları CyberPanel'in kullandığı `cyberpanel` veritabanındaki PowerDNS tablolarında kalır; Poweradmin'in kendi tabloları ayrı `poweradmin` veritabanında.
- Poweradmin kullanıcısı yalnızca 7 PowerDNS tablosunda SELECT/INSERT/UPDATE/DELETE yetkisine sahip.
- Poweradmin kurulumda GitHub'dan indirilir, sha256 doğrulanır.

Kurulum: `bash install.sh` · Kaldırma: `bash /opt/agfo-dns/uninstall.sh` (`AGFO_DNS_PURGE=1` ile her şey).
İlk kurulumda oluşan şifreler: `/root/agfo-dns-credentials.txt`.

## Kendi alan adıyla yayın (1.1.1)

Netcup'ta Domain Center **https://agfo.net.tr** adresinde de açılır. `agfo.net.tr` CyberPanel sitesinin
`/usr/local/lsws/conf/vhosts/agfo.net.tr/vhost.conf` dosyasına işaretli blok eklendi:

```
# agfo-domain-center:start
extprocessor agfodc { type proxy; address https://127.0.0.1:8827 ... }
context / { type proxy; handler agfodc }
# agfo-domain-center:end
```

`config.json` → `public_url = https://agfo.net.tr/` (menü bağlantısı `public_url + ?t=login_token`).
Kaldırmak için işaretli bloğu silip OpenLiteSpeed'i yeniden yükleyin; 8827 doğrudan erişim her durumda çalışır.
CyberPanel sitenin vhost dosyasını yeniden yazarsa blok yeniden eklenmelidir.
