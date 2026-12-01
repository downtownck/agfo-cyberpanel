#!/bin/bash
# Manifeste göre izsiz kaldırma. AGFO_KEEP_CONFIG=1: anahtar/istemciler kalır.
# AGFO_UNINSTALL_BACKUP=1: ayarlar /root altına tar.gz olarak yedeklenir.
set -euo pipefail
exec 2>&1
SLUG=agfo-mail-gate
MANIFEST=/var/lib/agfo/installed/$SLUG.json
STATE=/var/lib/agfo/mail-gate
[ "$(id -u)" = 0 ] || { echo 'Root gerekli'; exit 1; }
if [ ! -f "$MANIFEST" ]; then echo 'Kurulu değil (manifest yok).'; exit 0; fi
VER=$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("version",""))' "$MANIFEST")

systemctl disable --now "$SLUG.service" >/dev/null 2>&1 || true
rm -f "/etc/systemd/system/$SLUG.service"
systemctl daemon-reload

if [ "${AGFO_UNINSTALL_BACKUP:-0}" = 1 ] && [ -d "$STATE" ]; then
  B="/root/agfo-uninstall-$SLUG-$VER-$(date +%Y%m%d%H%M%S).tar.gz"
  tar -czf "$B" -C /var/lib/agfo mail-gate && chmod 0600 "$B" && echo "Yedek: $B"
fi
if [ "${AGFO_KEEP_CONFIG:-0}" != 1 ]; then rm -rf "$STATE"; fi

rm -rf /opt/$SLUG
rm -f /usr/local/bin/$SLUG
if python3 -c 'import json,sys;sys.exit(0 if json.load(open(sys.argv[1])).get("user_created") else 1)' "$MANIFEST"; then
  if [ "${AGFO_KEEP_CONFIG:-0}" != 1 ]; then userdel agfo-mailgate >/dev/null 2>&1 || true; fi
fi
if [ "${AGFO_PURGE_ARCHIVE:-0}" = 1 ]; then rm -rf "/var/lib/agfo/packages/$SLUG"; fi
rm -f "$MANIFEST"

left=""
for p in /opt/$SLUG /usr/local/bin/$SLUG /etc/systemd/system/$SLUG.service; do [ -e "$p" ] && left="$left $p"; done
if [ "${AGFO_KEEP_CONFIG:-0}" != 1 ] && [ -e "$STATE" ]; then left="$left $STATE"; fi
if [ -n "$left" ]; then echo "Kalan iz:$left"; exit 1; fi
echo "Kaldırıldı: $SLUG $VER"
