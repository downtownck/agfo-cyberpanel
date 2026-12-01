#!/usr/bin/env bash
# AGFO Deploy Center uninstaller. Default: full removal incl. state (archive kept unless AGFO_PURGE_ARCHIVE=1).
set -uo pipefail
SLUG="agfo-deploy-center"
MANIFEST="/var/lib/agfo/installed/$SLUG.json"
STATE="/var/lib/agfo/deploy-center"
TPL="/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html"
[ "$(id -u)" = 0 ] || { echo "root gerekli"; exit 1; }
rm -f /var/lib/agfo/menu.d/$SLUG.json
if [ -f "$TPL" ]; then python3 - "$TPL" <<'PY'
import re, sys, os
p = sys.argv[1]; t = open(p, encoding="utf-8").read()
n = re.sub(r"\n?<!-- agfo-menu:agfo-deploy-center:start -->.*?<!-- agfo-menu:agfo-deploy-center:end -->", "", t, flags=re.S)
if n != t:
    st = os.stat(p); open(p + ".tmp", "w", encoding="utf-8").write(n); os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid); os.replace(p + ".tmp", p)
PY
fi
rm -f /usr/local/CyberCP/baseTemplate/templatetags/agfo_dc_menu.py
rm -rf /var/lib/agfo/deploy-center-menu
systemctl disable --now $SLUG.service 2>/dev/null
rm -f /etc/systemd/system/$SLUG.service /usr/local/bin/agfo-deploy
systemctl daemon-reload
if systemctl is-active -q firewalld; then firewall-cmd -q --zone=public --remove-port=8829/tcp; firewall-cmd -q --permanent --zone=public --remove-port=8829/tcp; fi
[ -s /root/hz.sh ] && $(cat /root/hz.sh) 'rm -rf /opt/agfo-deploy-center-agent' 2>/dev/null
rm -rf /opt/$SLUG
if [ "${AGFO_UNINSTALL_BACKUP:-0}" = 1 ] && [ -d "$STATE" ]; then tar czf "/root/agfo-uninstall-$SLUG-$(date +%Y%m%d%H%M%S).tar.gz" -C /var/lib/agfo deploy-center; fi
if [ "${AGFO_KEEP_CONFIG:-0}" = 1 ]; then :; elif [ "${AGFO_PURGE_ARCHIVE:-0}" = 1 ]; then rm -rf "$STATE"; else
  find "$STATE" -mindepth 1 -maxdepth 1 ! -name archive -exec rm -rf {} + 2>/dev/null; fi
[ "${AGFO_PURGE_ARCHIVE:-0}" = 1 ] && rm -rf /var/lib/agfo/packages/$SLUG
systemctl restart --no-block lscpd 2>/dev/null
rm -f "$MANIFEST"
echo "AGFO Deploy Center kaldırıldı$( [ "${AGFO_PURGE_ARCHIVE:-0}" = 1 ] || echo ' (eklenti arşivi korundu: '$STATE'/archive)')."
