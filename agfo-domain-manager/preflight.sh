#!/bin/bash
# Read-only capability scan. Never print passwords, keys or user mailboxes.
main() {
  local IP="${1:-}" P
  if [ "$(id -u)" != 0 ]; then echo 'Run as root'; return 1; fi
  if [ -z "$IP" ] || ! ip -j address show | python3 -c 'import json,sys; ip=sys.argv[1]; sys.exit(0 if any(x.get("local")==ip for i in json.load(sys.stdin) for x in i.get("addr_info",[])) else 1)' "$IP"; then
    echo 'Server IP mismatch'; return 1
  fi
  echo '=== PYTHON / COMMANDS ==='
  python3 --version
  for P in cyberpanel pdnsutil pdns_control mysql mysqldump wp curl dig agfo-menu agfo-trace-check agfo-pkg; do
    printf '%s: ' "$P"; command -v "$P" || echo missing
  done
  echo '=== CYBERPANEL CLI HELP ==='
  timeout 15 cyberpanel --help 2>&1 | head -150
  echo '=== POWERDNS VERSION ==='
  pdns_server --version 2>&1 | head -4
  echo '=== POWERDNS ZONE COMMANDS ==='
  pdnsutil --help 2>&1 | grep -E 'zone|meta|rrset' | head -100
  echo '=== DNS SQL SCHEMA (COLUMN NAMES ONLY) ==='
  local PW
  if [ -r /etc/cyberpanel/mysqlPassword ]; then
    PW=$(head -n1 /etc/cyberpanel/mysqlPassword | tr -d '\r\n')
    MYSQL_PWD="$PW" mysql --no-defaults -uroot -N -e "SELECT TABLE_NAME,COLUMN_NAME,COLUMN_TYPE FROM information_schema.COLUMNS WHERE TABLE_SCHEMA='cyberpanel' AND TABLE_NAME IN ('domains','records','domainmetadata') ORDER BY TABLE_NAME,ORDINAL_POSITION;"
    MYSQL_PWD="$PW" mysql --no-defaults -uroot -N -e "SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA='cyberpanel' AND (TABLE_NAME LIKE '%mail%' OR TABLE_NAME LIKE '%website%' OR TABLE_NAME LIKE '%database%') ORDER BY TABLE_NAME;"
    unset PW
  else echo 'CyberPanel password file unavailable'; fi
  echo '=== LOCAL LISTENERS ==='
  ss -lnt | grep -E ':(53|80|443|8090|8825|18825)[[:space:]]' || true
  echo '=== AGFO MENU REGISTRY ==='
  for P in /var/lib/agfo/menu.d /var/lib/agfo/installed /var/lib/agfo/server.json /opt/agfo-app-store/app; do
    [ -e "$P" ] && echo "exists: $P" || echo "missing: $P"
  done
  echo '=== VHOST EXAMPLE (OWNER AND ROOT ONLY) ==='
  find /usr/local/lsws/conf/vhosts -mindepth 2 -maxdepth 2 -name vhost.conf -print 2>/dev/null | head -3 | while read -r P; do
    printf '%s\n' "$P"; grep -E '^\s*(extUser|extGroup|docRoot)\s+' "$P" | head -5
  done
  echo '=== PHP BINARIES ==='
  find /usr/local/lsws -maxdepth 3 -type f -name lsphp -print 2>/dev/null
  echo '=== DONE ==='
}
main "$@"
