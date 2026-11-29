#!/bin/bash
# Domain Manager: DNS worker and HTTPS management panel.
set -euo pipefail
umask 077
export PYTHONDONTWRITEBYTECODE=1
APP_VERSION=0.5.0
APP=/opt/agfo-domain-manager
STATE=/var/lib/agfo/domain-manager
MANIFEST=/var/lib/agfo/installed/agfo-domain-manager.json
UNIT=agfo-domain-manager-dns
SRC=$(cd -- "$(dirname -- "$0")" && pwd)
[ "$(id -u)" = 0 ] || { echo 'Root required'; exit 1; }
PYTHONPATH="$SRC" python3 -c 'import package_archive; from pathlib import Path; package_archive.payload(Path(package_archive.__file__).parent)'
# A managed 0.4.x installation uses a guarded in-place update; authentication and DNS data are preserved; the owned menu and timer are upgraded.
if [ -f "$MANIFEST" ] && [ -f "$STATE/panel-config.json" ] && python3 - "$MANIFEST" <<'PYUP'
import json,sys
m=json.load(open(sys.argv[1]));sys.exit(0 if m.get('slug')=='agfo-domain-manager' and m.get('version') in ('0.4.0','0.4.1','0.4.2','0.5.0') else 1)
PYUP
then
 exec python3 "$SRC/upgrade_dashboard.py"
fi
for P in python3 mysql pdnsutil pdns_control dig tailscale systemctl ssh; do command -v "$P" >/dev/null || { echo "Missing: $P"; exit 1; }; done
systemctl is-active --quiet pdns || { echo 'PowerDNS is not active'; exit 1; }
# Verify local addresses against the two known authoritative names, not a guessed hostname.
ROLE=$(python3 - <<'PY'
import json,os,subprocess,ipaddress
local={a['local'] for i in json.loads(subprocess.check_output(['ip','-j','-4','addr'],text=True)) for a in i.get('addr_info',[])}
roles=[]
for role,host in [('netcup','ns1.agfocert.net'),('hetzner','ns2.agfocert.net')]:
    p=subprocess.run(['dig','+short','+time=3','+tries=1',host,'A'],capture_output=True,text=True)
    if any(x in local for x in p.stdout.splitlines()): roles.append(role)
explicit=os.environ.get('AGFO_SERVER','')
if explicit and explicit not in ('netcup','hetzner'): raise SystemExit('Invalid AGFO_SERVER')
if len(roles)!=1 or (explicit and roles[0]!=explicit): raise SystemExit('Cannot verify local DNS role from public NS A records; no changes made')
print(roles[0])
PY
)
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
# Check installed SQL backend schema without exposing credentials.
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$SRC" python3 - <<'PY'
import dns_sync as d
assert isinstance(d.zones(),dict)
assert d.tail_ip()
print('Database and Tailscale preflight OK')
PY
# Do not interrupt a running web job during upgrade.
if [ "$ROLE" = netcup ] && systemctl is-active --quiet agfo-domain-manager-panel.service; then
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
for F in "$SRC"/*.py "$SRC"/*.md "$SRC"/*.txt "$SRC"/VERSION "$SRC"/release.json "$SRC"/*.html "$SRC"/*.sh; do install -m 0644 "$F" "$TMP/$(basename "$F")"; done
cp -a "$SRC/examples" "$TMP/"
cp -a "$SRC/docs" "$TMP/"
chmod 0755 "$TMP" "$TMP/uninstall.sh" "$TMP/preflight.sh"
if [ -d "$APP" ]; then BACKUP=$(mktemp -d /opt/.agfo-domain-manager-backup-XXXXXXXX); rmdir "$BACKUP"; mv "$APP" "$BACKUP"; fi
mv "$TMP" "$APP"
if [ ! -f "$STATE/config.json" ]; then
 python3 - "$STATE/config.json" "$ROLE" <<'PY'
import json,os,sys,subprocess,ipaddress
path,role=sys.argv[1:]; cfg={'role':role}
if role=='netcup':
    peer=os.environ.get('AGFO_DM_PEER','')
    if not peer:
        out=subprocess.check_output(['dig','+short','+time=3','+tries=1','ns2.agfocert.net','A'],text=True).splitlines()
        if len(out)!=1: raise SystemExit('NS2 IP is ambiguous')
        peer=out[0]
    cfg.update(peer=str(ipaddress.IPv4Address(peer)),key=os.environ.get('AGFO_DM_KEY','/root/.ssh/agfo-sync'),auto_acl=True)
with open(path,'x') as f: json.dump(cfg,f,indent=2)
PY
fi
python3 - "$MANIFEST" "$ROLE" "$APP_VERSION" <<'PY'
import json,sys
p,role,version=sys.argv[1:]
from pathlib import Path
old=json.loads(Path(p).read_text()) if Path(p).exists() else {}
old.update(slug='agfo-domain-manager',version=version,server=role,paths=['/opt/agfo-domain-manager'],state='/var/lib/agfo/domain-manager')
old['units']=list(dict.fromkeys(old.get('units',[])+(['agfo-domain-manager-dns.service','agfo-domain-manager-dns.timer'] if role=='netcup' else [])))
old.setdefault('ports',[])
with open(p,'w') as f: json.dump(old,f,indent=2)
PY
if [ -n "$BACKUP" ]; then echo "Previous code retained: $BACKUP"; fi
if [ "$ROLE" = hetzner ]; then
 python3 "$APP/dns_sync.py" identity
 echo 'Optional legacy secondary helper installed. Normal deployment needs only Netcup.'
 exit 0
fi
cat > "/etc/systemd/system/$UNIT.service" <<'EOF'
[Unit]
Description=AGFO Domain Manager DNS reconciliation
After=network-online.target pdns.service tailscaled.service
Wants=network-online.target
[Service]
Type=oneshot
User=root
UMask=0077
ExecStart=/usr/bin/python3 /opt/agfo-domain-manager/dns_sync.py sync
TimeoutStartSec=20min
Nice=10
IOSchedulingClass=idle
EOF
python3 "$APP/dns_timer.py" render > "/etc/systemd/system/$UNIT.timer"
systemd-analyze verify "/etc/systemd/system/$UNIT.service" "/etc/systemd/system/$UNIT.timer"
systemctl daemon-reload
python3 "$APP/dns_timer.py" verify
# Full reconciliation is intentionally outside the HTTP installer request.
# The worker independently verifies peer identity, zone scope and AXFR before writes.
systemctl enable --now "$UNIT.timer"
systemctl start --no-block "$UNIT.service"
echo 'DNS worker installed; verification queued, not yet verified.'
bash "$SRC/install-panel.sh"
python3 "$SRC/package_archive.py" retain
echo 'Check: python3 /opt/agfo-domain-manager/dns_sync.py status'
