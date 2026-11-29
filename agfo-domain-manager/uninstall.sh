#!/bin/bash
set -euo pipefail
[ "$(id -u)" = 0 ] || exit 1
M=/var/lib/agfo/installed/agfo-domain-manager.json
[ -f "$M" ] || { echo 'No managed installation'; exit 0; }
ROLE=$(python3 -c 'import json,sys; m=json.load(open(sys.argv[1])); assert m["slug"]=="agfo-domain-manager"; print(m["server"])' "$M")
if [ "$ROLE" = netcup ]; then
 if [ -f /opt/agfo-domain-manager/panel_setup.py ]; then
  python3 /opt/agfo-domain-manager/panel_setup.py remove-menu || { echo 'Menu removal blocked or rolled back; service removal was not started'; exit 1; }
 fi
 systemctl disable --now agfo-domain-manager-panel.service 2>/dev/null || true
 rm -f /etc/systemd/system/agfo-domain-manager-panel.service
 python3 - "$M" <<'PYFW'
import json,sys,subprocess,shutil
for p in json.load(open(sys.argv[1])).get('ports',[]):
 if p.get('via')!='firewalld' or p.get('port')!=8825 or not shutil.which('firewall-cmd'):continue
 for permanent,key in [(False,'runtime_added'),(True,'permanent_added')]:
  if p.get(key):subprocess.run(['firewall-cmd']+(['--permanent'] if permanent else [])+['--zone='+p['zone'],'--remove-port=8825/tcp'],check=False)
PYFW
 systemctl disable --now agfo-domain-manager-dns.timer || true
 systemctl stop agfo-domain-manager-dns.service
 rm -f /etc/systemd/system/agfo-domain-manager-dns.timer /etc/systemd/system/agfo-domain-manager-dns.service
 systemctl daemon-reload
fi
# Existing DNS data, ACLs, and private job state remain intact.
rm -rf /opt/agfo-domain-manager
rm -f "$M"
echo 'Worker removed; DNS zones and private state retained. Own CyberPanel menu removal reload is pending with guarded rollback.'
