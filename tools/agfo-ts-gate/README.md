# agfo-ts-gate

Bir web adresini yalnız kişisel Tailscale cihazlarına açar; diğerleri 404 görür. Kural, OpenLiteSpeed vhost dosyasına
işaretli blok olarak yazılır, uygulamanın kendisine dokunulmaz. Sertifika yenileme yolu açık kalır.

```bash
install -m 0755 agfo-ts-gate /usr/local/sbin/agfo-ts-gate
echo '{"deny": ["<sunucuların Tailscale adresleri>"]}' > /etc/agfo/ts-gate.json
echo '17 * * * * root /usr/local/sbin/agfo-ts-gate check' > /etc/cron.d/agfo-ts-gate
agfo-ts-gate on ornek.com
agfo-ts-gate off all      # acil durumda geri aç
```

Kaldırma: `agfo-ts-gate off all`, sonra bu üç dosyayı silin.
