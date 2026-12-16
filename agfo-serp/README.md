# AGFO SERP

Google arama sonuçlarını sunucunun bulunduğu ülkeden, gerçek bir tarayıcıyla (Playwright + Chromium, görünmez) alır. İlk kurulum: **agspain** (İspanya, Clouding). CMX Plus 2.7.1+ "Google · ES" sekmesi bu servisi kullanır.

- Yalnızca Tailscale adresinde dinler (port 8890); her istek `X-AGFO-Key` başlığı ister.
- `GET /search?q=&hl=es&gl=es&host=www.google.es&start=0` → `{"status":"ok|blocked|consent|error","urls":[...]}`
- Her istekte tarayıcı açılıp kapanır (1 GB RAM için); tek seferde bir istek. Swap yoksa 512 MB swap ekler.
- CyberPanel sunucusu değildir: menü girdisi yoktur.

Kurulum (agspain, root):

    apt-get install -y unzip
    curl -fsSL -o /tmp/agfo-serp.zip https://github.com/downtownck/agfo-cyberpanel/raw/main/packages/agfo-serp/agfo-serp-1.0.0.zip
    rm -rf /tmp/agfo-serp && unzip -q /tmp/agfo-serp.zip -d /tmp/agfo-serp && bash /tmp/agfo-serp/install.sh

Kaldırma: `bash /opt/agfo-serp/uninstall.sh` (`AGFO_KEEP_CONFIG=1` anahtarı korur).
