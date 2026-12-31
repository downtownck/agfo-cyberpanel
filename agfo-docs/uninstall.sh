#!/usr/bin/env bash
# AGFO Belgeler (agfo-docs) uninstaller. Default: full removal, documents included.
#   AGFO_KEEP_CONFIG=1      keep /var/lib/agfo/docs (settings and documents)
#   AGFO_UNINSTALL_BACKUP=1 save /var/lib/agfo/docs to /root before removal
#   AGFO_PURGE_ARCHIVE=1    also remove the package archive in /var/lib/agfo/packages/agfo-docs
set -uo pipefail
SLUG="agfo-docs"
MANIFEST="/var/lib/agfo/installed/agfo-docs.json"
TPL="/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html"
[ "$(id -u)" = 0 ] || { echo "root gerekli"; exit 1; }
VER="$(cat /opt/agfo-docs/VERSION 2>/dev/null || echo x)"
PORT="$(python3 -c 'import json,sys
try:
    m=json.load(open(sys.argv[1])); print(" ".join("%s:%s" % (p["port"], p["via"]) for p in m.get("ports", [])))
except Exception:
    print("8834:firewalld")' "$MANIFEST")"

rm -f /var/lib/agfo/menu.d/agfo-docs.json
if [ -f "$TPL" ]; then python3 - "$TPL" <<'PY'
import re, sys, os
p = sys.argv[1]; t = open(p, encoding="utf-8").read()
n = re.sub(r"\n?<!-- agfo-menu:agfo-docs:start -->.*?<!-- agfo-menu:agfo-docs:end -->", "", t, flags=re.S)
if n != t:
    st = os.stat(p); open(p + ".tmp", "w", encoding="utf-8").write(n); os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid); os.replace(p + ".tmp", p)
PY
fi
rm -f /usr/local/CyberCP/baseTemplate/templatetags/agfo_docs_menu.py
rm -rf /var/lib/agfo/docs-menu
systemctl disable --now agfo-docs.service 2>/dev/null
rm -f /etc/systemd/system/agfo-docs.service
systemctl daemon-reload
for pv in $PORT; do
  p="${pv%%:*}"; via="${pv##*:}"
  case "$p" in ''|*[!0-9]*) continue;; esac
  if [ "$via" = firewalld ] && systemctl is-active -q firewalld; then
    firewall-cmd -q --zone=public --remove-port=$p/tcp; firewall-cmd -q --permanent --zone=public --remove-port=$p/tcp
  elif [ "$via" = ufw ] && command -v ufw >/dev/null; then
    ufw delete allow $p/tcp >/dev/null
  fi
done
rm -rf /opt/agfo-docs /opt/agfo-docs.new
if [ "${AGFO_UNINSTALL_BACKUP:-0}" = 1 ] && [ -d /var/lib/agfo/docs ]; then
  tar czf "/root/agfo-uninstall-agfo-docs-$VER-$(date +%Y%m%d%H%M%S).tar.gz" -C /var/lib/agfo docs && echo "yedek: /root/agfo-uninstall-agfo-docs-$VER-*.tar.gz"
fi
[ "${AGFO_KEEP_CONFIG:-0}" = 1 ] || rm -rf /var/lib/agfo/docs
[ "${AGFO_PURGE_ARCHIVE:-0}" = 1 ] && rm -rf /var/lib/agfo/packages/agfo-docs
systemctl restart --no-block lscpd 2>/dev/null
rm -f "$MANIFEST"
command -v agfo-trace-check >/dev/null && agfo-trace-check agfo-docs
echo "AGFO Belgeler kaldirildi$( [ "${AGFO_KEEP_CONFIG:-0}" = 1 ] && echo ' (belgeler ve ayarlar korundu: /var/lib/agfo/docs)')."
