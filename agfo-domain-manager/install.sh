#!/bin/bash
# Domain Manager: DNS worker and HTTPS management panel.
set -euo pipefail
exec 2>&1
umask 077
export PYTHONDONTWRITEBYTECODE=1
APP_VERSION=0.8.11
APP=/opt/agfo-domain-manager
STATE=/var/lib/agfo/domain-manager
MANIFEST=/var/lib/agfo/installed/agfo-domain-manager.json
UNIT=agfo-domain-manager-dns
SRC=$(cd -- "$(dirname -- "$0")" && pwd)
cd -- "$SRC"
[ "$(id -u)" = 0 ] || { echo 'Root required'; exit 1; }
PYTHONPATH="$SRC" python3 -c 'import package_archive; from pathlib import Path; package_archive.payload(Path(package_archive.__file__).parent)'
# Role validation is read-only and precedes upgrade submission and every write.
ROLE=$(PYTHONPATH="$SRC" python3 "$SRC/mail_config.py" role)
[ "$ROLE" = netcup ] || { echo 'Domain Manager yalnız Netcup sunucusuna kurulur. Hetzner işlemleri Netcup panelinden yürütülür; bu sunucuda değişiklik yapılmadı.'; exit 1; }
# Managed upgrades run from a verified durable copy, outside Runner's HTTP request.
if [ -f "$MANIFEST" ] && [ -f "$STATE/panel-config.json" ] && python3 - "$MANIFEST" <<'PYUP'
import json,sys
m=json.load(open(sys.argv[1]));sys.exit(0 if m.get('slug')=='agfo-domain-manager' and m.get('version') in ('0.4.0','0.4.1','0.4.2','0.5.0','0.5.1','0.5.2','0.5.3','0.5.4','0.6.0','0.6.1','0.6.2','0.7.0','0.7.1','0.7.2','0.7.3','0.7.4','0.7.5','0.7.6','0.7.7','0.8.0','0.8.1','0.8.2','0.8.3','0.8.4','0.8.5','0.8.6','0.8.7','0.8.8','0.8.9','0.8.10','0.8.11') else 1)
PYUP
then
 exec python3 "$SRC/upgrade_queue.py" submit
fi
for P in python3 systemctl dig ip; do command -v "$P" >/dev/null || { echo "Missing: $P"; exit 1; }; done
for P in mysql pdnsutil pdns_control tailscale ssh; do command -v "$P" >/dev/null || { echo "Eksik komut: $P"; exit 1; }; done
systemctl is-active --quiet pdns || { echo 'PowerDNS çalışmıyor'; exit 1; }
# Do not adopt or overwrite an unrelated application or service.
if [ -e "$APP" ] && [ ! -f "$MANIFEST" ]; then echo 'Existing unmanaged app; refusing overwrite'; exit 1; fi
if [ ! -f "$MANIFEST" ] && { [ -e "/etc/systemd/system/$UNIT.service" ] || [ -e "/etc/systemd/system/$UNIT.timer" ]; }; then echo 'Existing unmanaged unit; refusing overwrite'; exit 1; fi
[ ! -L "$APP" ] && [ ! -L "$STATE" ] || { echo 'Unexpected symlink'; exit 1; }
if [ -f "$STATE/config.json" ]; then
 python3 - "$STATE/config.json" "$ROLE" <<'PY'
import json,sys
assert json.load(open(sys.argv[1]))['role']==sys.argv[2], 'Role mismatch'
PY
fi
# The sole Netcup installation retains the existing DNS database prerequisites.
 PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$SRC" python3 - <<'PYDNS'
import dns_sync as d
assert isinstance(d.zones(),dict)
assert d.tail_ip()
print('Database and Tailscale preflight OK')
PYDNS
# Private peer settings are verified before application, service or menu changes.
install -d -m 0700 "$STATE"
if [ ! -f "$STATE/config.json" ]; then
 python3 - "$STATE/config.json" "$ROLE" <<'PY'
import json,os,sys
path,role=sys.argv[1:]; cfg={'role':role,'key':os.environ.get('AGFO_DM_KEY','/root/.ssh/agfo-sync'),'auto_acl':True}
peer=os.environ.get('AGFO_DM_PEER','').strip()
if peer:cfg['peer']=peer
with open(path,'x') as f: json.dump(cfg,f,indent=2)
PY
fi
python3 "$SRC/ssh_transport.py" configure
# Do not interrupt a running web job during upgrade.
if systemctl is-active --quiet agfo-domain-manager-panel.service; then
 if [ -f "$STATE/panel-job.json" ] && python3 - "$STATE/panel-job.json" <<'PYJOB'
import json,sys
sys.exit(0 if json.load(open(sys.argv[1])).get('state')=='running' else 1)
PYJOB
 then echo 'A web job is running; upgrade refused to protect data.'; exit 1; fi
 systemctl stop agfo-domain-manager-panel.service
fi
# Install candidate code atomically. Preserve config and any existing state.
install -d -m 0755 /var/lib/agfo/installed
install -d -m 0700 "$STATE"
TMP=$(mktemp -d /opt/.agfo-domain-manager-XXXXXXXX)
BACKUP=""
trap 'rm -rf "$TMP"' EXIT
PYTHONPATH="$SRC" python3 - "$SRC" "$TMP" <<'PYCOPY'
from pathlib import Path
import os,shutil,sys
import package_archive
source,target=map(Path,sys.argv[1:])
release,files=package_archive.payload(source)
for row in files:
    path=target/row['path'];path.parent.mkdir(parents=True,exist_ok=True,mode=0o755)
    shutil.copyfile(source/row['path'],path);path.chmod(row['mode'])
shutil.copyfile(source/'release.json',target/'release.json')
(target/'release.json').chmod(0o644)
for path in target.rglob('*'):
    if path.is_dir():path.chmod(0o755)
PYCOPY
chmod 0755 "$TMP" "$TMP/uninstall.sh" "$TMP/preflight.sh"
if [ -d "$APP" ]; then BACKUP=$(mktemp -d /opt/.agfo-domain-manager-backup-XXXXXXXX); rmdir "$BACKUP"; mv "$APP" "$BACKUP"; fi
mv "$TMP" "$APP"

python3 - "$MANIFEST" "$ROLE" "$APP_VERSION" <<'PY'
import json,sys
p,role,version=sys.argv[1:]
from pathlib import Path
old=json.loads(Path(p).read_text()) if Path(p).exists() else {}
old.update(slug='agfo-domain-manager',version=version,server=role,paths=['/opt/agfo-domain-manager'],state='/var/lib/agfo/domain-manager')
old['units']=list(dict.fromkeys(old.get('units',[])+['agfo-domain-manager-dns.service','agfo-domain-manager-dns.timer']))
old.update(dns_interval_minutes=15,mail_interval_minutes=15)
old.setdefault('ports',[])
with open(p,'w') as f: json.dump(old,f,indent=2)
PY
if [ -n "$BACKUP" ]; then echo "Previous code retained: $BACKUP"; fi
# Detection and template rendering do not create mailboxes or write DNS records.
python3 "$APP/mail_config.py" initialize
(cd -- "$APP" && PYTHONPATH="$APP" python3 -c 'import upgrade_dashboard; print(upgrade_dashboard.render_service(),end="")') > "/etc/systemd/system/$UNIT.service"
python3 "$APP/dns_timer.py" render > "/etc/systemd/system/$UNIT.timer"
systemd-analyze verify "/etc/systemd/system/$UNIT.service" "/etc/systemd/system/$UNIT.timer"
systemctl daemon-reload
python3 "$APP/dns_timer.py" verify
# Full reconciliation is intentionally outside the HTTP installer request.
# The worker independently verifies peer identity, zone scope and AXFR before writes.
systemctl enable --now "$UNIT.timer"
systemctl start --no-block "$UNIT.service"
echo 'DNS/mail checks installed; verification queued, not yet verified.'
bash "$APP/install-panel.sh"
python3 "$SRC/package_archive.py" retain
echo 'Mail status: /var/lib/agfo/domain-manager/mail-status.json'
if [ "$ROLE" = netcup ]; then echo 'DNS status: python3 /opt/agfo-domain-manager/dns_sync.py status'; fi
