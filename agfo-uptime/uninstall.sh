#!/bin/bash
# AGFO Uptime kaldirma (iz birakmaz). AGFO_KEEP_CONFIG=1: izleme verisi ve ayarlar kalir.
set -uo pipefail
[ "$(id -u)" = 0 ] || exit 1
M=/var/lib/agfo/installed/agfo-uptime.json
HP="$(python3 -c "import json;print([p['port'] for p in json.load(open('$M'))['ports'] if p['via']=='tailscale-serve'][0])" 2>/dev/null || echo 8443)"
tailscale serve --https="$HP" off >/dev/null 2>&1 || true
systemctl disable --now agfo-uptime >/dev/null 2>&1 || true
rm -f /etc/systemd/system/agfo-uptime.service
systemctl daemon-reload
if [ "${AGFO_KEEP_CONFIG:-0}" = 1 ]; then
  rm -rf /opt/agfo-uptime/kuma /opt/agfo-uptime/node /opt/agfo-uptime/app
else
  rm -rf /opt/agfo-uptime /var/lib/agfo-uptime
  userdel agfo-uptime >/dev/null 2>&1 || true
fi
rm -f /var/lib/agfo/installed/agfo-uptime.json
LEFT=""
for p in /etc/systemd/system/agfo-uptime.service "$M"; do [ -e "$p" ] && LEFT="$LEFT $p"; done
if [ "${AGFO_KEEP_CONFIG:-0}" != 1 ]; then
  for p in /opt/agfo-uptime /var/lib/agfo-uptime; do [ -e "$p" ] && LEFT="$LEFT $p"; done
fi
[ -z "$LEFT" ] || { echo "[agfo-uptime] kalan iz:$LEFT"; exit 2; }
echo "[agfo-uptime] kaldirildi"
