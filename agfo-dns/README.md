# AGFO DNS

PowerDNS bölgelerini düzenlemek için [Poweradmin](https://github.com/poweradmin/poweradmin) (4.4 LTS) ve önünde AGFO paneli (TLS, menü jetonu, IP kilidi, kaba kuvvet kilidi). Port 8827.

- DNS kayıtları CyberPanel'in kullandığı `cyberpanel` veritabanındaki PowerDNS tablolarında kalır; Poweradmin'in kendi tabloları ayrı `poweradmin` veritabanında.
- Poweradmin kullanıcısı yalnızca 7 PowerDNS tablosunda SELECT/INSERT/UPDATE/DELETE yetkisine sahip.
- Poweradmin kurulumda GitHub'dan indirilir, sha256 doğrulanır.

Kurulum: `bash install.sh` · Kaldırma: `bash /opt/agfo-dns/uninstall.sh` (`AGFO_DNS_PURGE=1` ile her şey).
İlk kurulumda oluşan şifreler: `/root/agfo-dns-credentials.txt`.
