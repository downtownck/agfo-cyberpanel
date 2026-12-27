# AGFO Motor

CyberPanel olmayan sunucuda site işlemleri: listeleme, açma, silme (önce yedek), WordPress kurulumu. OpenLiteSpeed, lsphp, MariaDB ve WP-CLI kullanır; yalnız Python standart kütüphanesi.

Panelin ekranlarıyla Domain Manager'ın dilinde konuşur, yalnız `127.0.0.1` dinler. Aynı işler komut satırından da yapılır: `agfo-motor list | create | delete`.

- Ayar: `/etc/agfo/motor.json` (`token`, `port`, `preview_suffix`, `preview_port`), 0600.
- Kayıt: `/var/lib/agfo/sites/<alan adı>.json`. Kaydı olmayan ya da `protected` işaretli siteye dokunulmaz.
- Silinen sitenin yedeği: `/var/lib/agfo/site-archives/<alan adı>/`.
