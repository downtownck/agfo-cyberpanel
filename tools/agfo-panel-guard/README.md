# agfo-panel-guard

AGFO Panel'i CyberPanel, web sunucusu ya da PHP güncellemesinden sonra tek komutla geri getirir.
Her gece panel sağlamken yerel kopya alır (son 7). Kopyalar yalnız root'a açıktır.

```bash
install -m 0755 agfo-panel-guard /usr/local/sbin/agfo-panel-guard
echo '{"domain": "panel.ornek.com", "database": "panel_db"}' > /etc/agfo/panel-guard.json
echo '30 1 * * * root /usr/local/sbin/agfo-panel-guard save >> /var/log/agfo-panel-guard.log 2>&1' > /etc/cron.d/agfo-panel-guard

agfo-panel-guard check
agfo-panel-guard save        # güncellemeden hemen önce
agfo-panel-guard restore     # bozulursa: adım adım onarır, panel çalışınca durur
agfo-panel-guard restore --db   # veritabanı da (kopyadan sonra yazılanlar kaybolur)
```

Kaldırma: bu üç dosyayı ve `/var/backups/agfo-panel` klasörünü silin.
