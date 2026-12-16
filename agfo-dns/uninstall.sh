#!/bin/bash
# AGFO DNS kaldirma. DNS kayitlarina (cyberpanel veritabani) dokunmaz.
#   AGFO_DNS_PURGE=1   poweradmin veritabanini, db kullanicisini ve ayarlari da sil
set -euo pipefail
DIR=/opt/agfo-dns
[ "$(id -u)" = 0 ] || exit 1
export HOME=/root
if ! mysql -Ne "select 1" >/dev/null 2>&1 && [ -r /etc/cyberpanel/mysqlPassword ]; then
  MYCNF="$(mktemp)"; chmod 600 "$MYCNF"; trap 'rm -f "$MYCNF"' EXIT
  printf '[client]\nuser=root\npassword="%s"\n' "$(head -n1 /etc/cyberpanel/mysqlPassword | tr -d '\r\n')" > "$MYCNF"
  mysql() { command mysql --defaults-extra-file="$MYCNF" "$@"; }
fi
systemctl disable --now agfo-dns-watch.timer agfo-dns agfo-dns-php >/dev/null 2>&1 || true
rm -f /etc/systemd/system/agfo-dns-watch.service /etc/systemd/system/agfo-dns-watch.timer /etc/systemd/system/agfo-dns.service /etc/systemd/system/agfo-dns-php.service
systemctl daemon-reload
rm -f /usr/local/sbin/agfo-dc-ssh
PORT="$(python3 -c "import json;print(json.load(open('$DIR/config/config.json')).get('port',8827))" 2>/dev/null || echo 8827)"
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd -q --permanent --remove-port="$PORT/tcp" || true; firewall-cmd -q --reload || true
elif command -v ufw >/dev/null; then ufw delete allow "$PORT/tcp" >/dev/null 2>&1 || true; fi
T=/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html
if grep -q 'agfo-menu:agfo-dns:start' "$T" 2>/dev/null; then
  python3 - "$T" <<'PY'
import re,sys
p=sys.argv[1]; s=open(p).read()
s=re.sub(r'\n?[ \t]*<!-- agfo-menu:agfo-dns:start -->.*?<!-- agfo-menu:agfo-dns:end -->\n?','\n',s,flags=re.S)
open(p,'w').write(s)
PY
  systemctl restart lscpd || true
fi
if [ "${AGFO_DNS_PURGE:-0}" = 1 ]; then
  mysql -e "DROP DATABASE IF EXISTS poweradmin; DROP USER IF EXISTS 'agfo_dns'@'localhost'; FLUSH PRIVILEGES;" || true
  rm -rf "${DIR:?}"
  rm -f /root/agfo-dns-credentials.txt
  rm -rf /etc/agfo/dc-ssh; rm -f /etc/agfo/dc-ssh-hosts.json
  echo "[agfo-dns] tamamen kaldirildi"
else
  mysql -e "REVOKE ALL PRIVILEGES, GRANT OPTION FROM 'agfo_dns'@'localhost';" >/dev/null 2>&1 || true
  find "$DIR" -mindepth 1 -maxdepth 1 ! -name config -exec rm -rf {} +
  echo "[agfo-dns] kaldirildi; ayarlar $DIR/config, /etc/agfo/dc-ssh ve poweradmin veritabani korundu (AGFO_DNS_PURGE=1 ile silinir)"
fi
userdel agfo-dns >/dev/null 2>&1 || true
rm -f /var/lib/agfo/installed/agfo-dns.json
