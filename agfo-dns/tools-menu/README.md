# Domain Center araç menüsü

`agfo-dc-tools-sync` (Netcup, root) CyberPanel'deki AGFO TOOLS menülerini okur (Netcup yerel, Hetzner Domain Manager'ın
Tailscale SSH bağlantısıyla) ve yazar:

- `/etc/agfo/dc-tools.json`: etiket, simge, sunucu (gizli bilgi yok, 0644). Domain Center sol menüsü bunu okur.
- `/etc/agfo/dc-links.json`: kimlik → giriş bağlantısı (giriş anahtarıyla, 0640 root:agfo-dns). Yalnız `/agfo/go?id=` okur ve yönlendirir.

Kurulum: betik `/usr/local/sbin/`, birimler `/etc/systemd/system/`; `systemctl enable --now agfo-dc-tools-sync.path agfo-dc-tools-sync.timer`.
Path birimi Netcup menü şablonu değişince, timer günde bir (Hetzner menüsü için) çalışır.

CyberPanel menüsünde olmayan araçlar `/etc/agfo/dc-extra-links.json` dosyasından eklenir (0600 root):
`[{"server": "Netcup", "label": "AGFO Panel", "icon": "window-sidebar", "url": "https://…/agfo/go?t=…"}]`.
