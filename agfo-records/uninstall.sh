#!/usr/bin/env bash
# AGFO Kayitlar kaldirma. Kayitlar sitelerde durur; yalniz bu arac ve baglantilar kaldirilir.
#   AGFO_KEEP_CONFIG=1        yetkiler ve ayarlar kalsin (site baglantilari yine kapanir)
#   AGFO_UNINSTALL_BACKUP=1   once ayarlari /root altina yedekle (site anahtarlari haric)
#   AGFO_PURGE_ARCHIVE=1      sunucudaki paket arsivini de sil
set -uo pipefail
SLUG="agfo-records"
DIR=/opt/agfo-records
STATE=/var/lib/agfo-records
MANIFEST="/var/lib/agfo/installed/$SLUG.json"
export PYTHONDONTWRITEBYTECODE=1
[ "$(id -u)" = 0 ] || { echo "root gerekli"; exit 1; }
VER="$(cat "$DIR/VERSION" 2>/dev/null || echo 0)"
systemctl disable --now agfo-records-sync.timer agfo-records.service >/dev/null 2>&1
if [ -f "$DIR/app/sync.py" ]; then python3 "$DIR/app/sync.py" off || echo "UYARI: bazi sitelerde baglanti kapatilamadi (Ayarlar > Panel baglantisi)"; fi
if [ -f "$DIR/app/patch.py" ]; then
  VH="$(python3 -c "import json;print(json.load(open('$MANIFEST'))['files_patched'][0]['path'])" 2>/dev/null)"
  if [ -n "$VH" ] && [ -f "$VH" ] && [ -n "$(python3 "$DIR/app/patch.py" vhost del "$VH")" ]; then /usr/local/lsws/bin/lswsctrl restart >/dev/null 2>&1 || systemctl restart lsws; fi
  if [ -f /etc/agfo/dc-extra-links.json ]; then python3 "$DIR/app/patch.py" menu del /etc/agfo/dc-extra-links.json; [ -x /usr/local/sbin/agfo-dc-tools-sync ] && /usr/local/sbin/agfo-dc-tools-sync >/dev/null 2>&1; fi
fi
PROOT="$(python3 -c "import json;print(next((f[:-len('/app/Filament/Pages/Kayitlar.php')] for f in json.load(open('$MANIFEST'))['files_added'] if f.endswith('/app/Filament/Pages/Kayitlar.php')),''))" 2>/dev/null)"
if [ -n "$PROOT" ] && [ -f "$PROOT/artisan" ] && [ -f "$DIR/panel.sh" ]; then bash "$DIR/panel.sh" del "$PROOT"; fi
if [ "${AGFO_UNINSTALL_BACKUP:-0}" = 1 ] && [ -d "$STATE" ]; then
  ( umask 077; tar czf "/root/agfo-uninstall-$SLUG-$VER-$(date +%Y%m%d-%H%M%S).tar.gz" --exclude=keys -C /var/lib agfo-records )
fi
rm -f /etc/systemd/system/agfo-records.service /etc/systemd/system/agfo-records-sync.service /etc/systemd/system/agfo-records-sync.timer /usr/local/bin/agfo-kayitlar
systemctl daemon-reload
rm -rf /opt/agfo-records
if [ "${AGFO_KEEP_CONFIG:-0}" = 1 ]; then rm -f /var/lib/agfo-records/data/sessions.json
else rm -rf /var/lib/agfo-records; userdel "$SLUG" >/dev/null 2>&1; fi
[ "${AGFO_PURGE_ARCHIVE:-0}" = 1 ] && rm -rf /var/lib/agfo/packages/agfo-records
rm -f "$MANIFEST"
LEFT=0
for p in /opt/agfo-records /usr/local/bin/agfo-kayitlar /etc/systemd/system/agfo-records.service; do [ -e "$p" ] && { echo "kalan iz: $p"; LEFT=1; }; done
echo "[$SLUG] $VER kaldirildi"
exit $LEFT
