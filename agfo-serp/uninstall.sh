#!/bin/bash
# AGFO SERP kaldirma (iz birakmaz). AGFO_KEEP_CONFIG=1: ayarlar (anahtar) kalir.
set -uo pipefail
[ "$(id -u)" = 0 ] || exit 1
M=/var/lib/agfo/installed/agfo-serp.json
systemctl disable --now agfo-serp >/dev/null 2>&1 || true
rm -f /etc/systemd/system/agfo-serp.service; systemctl daemon-reload
if [ -f /swapfile.agfo-serp ]; then
  swapoff /swapfile.agfo-serp 2>/dev/null || true; rm -f /swapfile.agfo-serp
  sed -i '/# agfo-serp$/d' /etc/fstab
fi
if [ "${AGFO_KEEP_CONFIG:-0}" = 1 ]; then
  find /opt/agfo-serp -mindepth 1 -maxdepth 1 ! -name config -exec rm -rf {} +
else
  rm -rf /opt/agfo-serp
fi
rm -rf /var/lib/agfo-serp
userdel agfo-serp >/dev/null 2>&1 || true
if [ -f "$M" ] && python3 -c "import json,sys;sys.exit(0 if any(p['name']=='python3-venv' and not p['preexisting'] for p in json.load(open('$M')).get('packages',[])) else 1)"; then
  apt-get remove -y -qq python3-venv >/dev/null 2>&1 || true
fi
rm -f "$M"
echo "[agfo-serp] kaldirildi"
