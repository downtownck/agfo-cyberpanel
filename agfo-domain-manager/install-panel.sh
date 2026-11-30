#!/bin/bash
set -euo pipefail
exec 2>&1
umask 077
APP=/opt/agfo-domain-manager
STATE=/var/lib/agfo/domain-manager
UNIT=agfo-domain-manager-panel
MANIFEST=/var/lib/agfo/installed/agfo-domain-manager.json
[ "$(id -u)" = 0 ] || exit 1
ROLE=$(PYTHONPATH="$APP" python3 "$APP/mail_config.py" role)
case "$ROLE" in netcup|hetzner) ;; *) echo 'Unknown server role'; exit 1 ;; esac
# Do not take over an existing port or unrelated unit.
if ss -H -ltn 'sport = :8825' | grep -q .; then echo 'TCP 8825 is already occupied; no panel change'; exit 1; fi
if [ -e "/etc/systemd/system/$UNIT.service" ] && ! grep -qx 'ExecStart=/usr/bin/python3 /opt/agfo-domain-manager/panel.py' "/etc/systemd/system/$UNIT.service"; then echo 'Unmanaged unit; refusing to overwrite'; exit 1; fi
BACKUP=$(mktemp -d "$STATE/panel-install-XXXXXXXX")
for F in "$STATE/panel-config.json" "$STATE/panel-initial-password" "/etc/systemd/system/$UNIT.service" "$MANIFEST" "$STATE/menu-status.json" "$STATE/menu-install-result.json"; do [ ! -f "$F" ] || cp -a "$F" "$BACKUP/$(basename "$F")"; done
RUNTIME_ADDED=0; PERMANENT_ADDED=0; ZONE=''; SUCCESS=0; MENU_PREPARED=0
rollback(){
 if [ "$SUCCESS" = 1 ]; then return; fi
 if [ "$MENU_PREPARED" = 1 ]; then python3 "$APP/panel_setup.py" rollback-menu || echo 'Menu rollback requires review; concurrent edits were preserved.'; fi
 systemctl disable --now "$UNIT.service" >/dev/null 2>&1 || true
 if [ "$RUNTIME_ADDED" = 1 ]; then firewall-cmd --zone="$ZONE" --remove-port=8825/tcp >/dev/null 2>&1 || true; fi
 if [ "$PERMANENT_ADDED" = 1 ]; then firewall-cmd --permanent --zone="$ZONE" --remove-port=8825/tcp >/dev/null 2>&1 || true; fi
 for F in "$STATE/panel-config.json" "$STATE/panel-initial-password" "/etc/systemd/system/$UNIT.service" "$MANIFEST" "$STATE/menu-status.json" "$STATE/menu-install-result.json"; do
  if [ -f "$BACKUP/$(basename "$F")" ]; then cp -a "$BACKUP/$(basename "$F")" "$F"; else rm -f "$F"; fi
 done
 systemctl daemon-reload || true
 if [ -f "$BACKUP/$UNIT.service" ]; then systemctl enable --now "$UNIT.service" || true; fi
 echo 'Panel setup failed; previous panel configuration restored. DNS worker left intact.'
}
trap rollback EXIT
PUBLIC=$(python3 "$APP/panel_setup.py" configure)
cat > "/etc/systemd/system/$UNIT.service" <<'EOF'
[Unit]
Description=AGFO Domain Manager HTTPS panel
After=network-online.target
Wants=network-online.target
[Service]
Type=simple
User=root
UMask=0077
WorkingDirectory=/opt/agfo-domain-manager
ExecStart=/usr/bin/python3 /opt/agfo-domain-manager/panel.py
Restart=on-failure
RestartSec=3s
[Install]
WantedBy=multi-user.target
EOF
systemd-analyze verify "/etc/systemd/system/$UNIT.service"
systemctl daemon-reload
systemctl enable --now "$UNIT.service"
IP=$(python3 -c 'import json;print(json.load(open("/var/lib/agfo/domain-manager/panel-config.json"))["bind"])')
# Self-probe only: verify TLS handshake and expected application response before opening firewall.
OK=0
for I in 1 2 3 4 5; do
 if curl -ksS --noproxy '*' --max-time 2 "https://$IP:8825/health" | python3 -c 'import json,sys;assert json.load(sys.stdin)=={"ok":True}' 2>/dev/null; then OK=1; break; fi
 sleep 1
done
[ "$OK" = 1 ] || { journalctl -u "$UNIT.service" -n 15 --no-pager; exit 1; }
# Prepare menu transaction only after live structure, WSGI identity and ACL render checks.
python3 "$APP/panel_setup.py" menu
MENU_PREPARED=1
# Only add this application's port; do not reload all firewall rules.
if [ "$ROLE" = netcup ] && command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
 IFACE=$(ip -j -4 addr | python3 -c 'import json,sys; ip=sys.argv[1];print(next(i["ifname"] for i in json.load(sys.stdin) if any(a.get("local")==ip for a in i.get("addr_info",[]))))' "$IP")
 ZONE=$(firewall-cmd --get-zone-of-interface="$IFACE" 2>/dev/null || true)
 if [ -z "$ZONE" ] || [ "$ZONE" = 'no zone' ]; then ZONE=$(firewall-cmd --get-default-zone); fi
 if ! firewall-cmd --zone="$ZONE" --query-port=8825/tcp >/dev/null 2>&1; then firewall-cmd --zone="$ZONE" --add-port=8825/tcp; RUNTIME_ADDED=1; fi
 if ! firewall-cmd --permanent --zone="$ZONE" --query-port=8825/tcp >/dev/null 2>&1; then firewall-cmd --permanent --zone="$ZONE" --add-port=8825/tcp; PERMANENT_ADDED=1; fi
elif [ "$ROLE" = netcup ] && command -v ufw >/dev/null && ufw status | grep -q '^Status: active'; then
 echo 'UFW is active. Panel is installed; allow TCP 8825 for your trusted IP if inaccessible.'
fi
python3 - "$MANIFEST" "$ZONE" "$RUNTIME_ADDED" "$PERMANENT_ADDED" <<'PY'
import json,sys,os
p,zone,runtime,perm=sys.argv[1:];d=json.load(open(p));u='agfo-domain-manager-panel.service';d['units']=list(dict.fromkeys(d.get('units',[])+[u]));prior=next((x for x in d.get('ports',[]) if x.get('port')==8825 and x.get('zone')==zone),{});d['ports']=[x for x in d.get('ports',[]) if x.get('port')!=8825]+([{'port':8825,'via':'firewalld','zone':zone,'runtime_added':runtime=='1' or prior.get('runtime_added',False),'permanent_added':perm=='1' or prior.get('permanent_added',False)}] if zone else []);d['panel_config']='/var/lib/agfo/domain-manager/panel-config.json';d['menu_marker']='agfo-menu:agfo-domain-manager';result=json.load(open('/var/lib/agfo/domain-manager/menu-install-result.json'));d['files_added']=list(dict.fromkeys(d.get('files_added',[])+result.get('files_added',[])));d['directories_added']=list(dict.fromkeys(d.get('directories_added',[])+result.get('directories_added',[])));d['files_patched']=[x for x in d.get('files_patched',[]) if x.get('marker')!='agfo-menu:agfo-domain-manager']+result.get('files_patched',[]);d['menu']='/var/lib/agfo/menu.d/agfo-domain-manager.json';d['menu_tag']='/usr/local/CyberCP/baseTemplate/templatetags/agfo_dm_menu.py';tmp=p+'.tmp';open(tmp,'w').write(json.dumps(d,indent=2));os.chmod(tmp,0o600);os.replace(tmp,p)
PY
# Queue only after all immediate writes and manifest updates have succeeded.
python3 "$APP/panel_setup.py" queue-menu
SUCCESS=1
printf '\nAGFO DOMAIN MANAGER %s\nPanel: %s\n' "$(cat "$APP/VERSION")" "$PUBLIC"
echo 'Existing password is retained. Private recovery file: /var/lib/agfo/domain-manager/panel-initial-password (never included in Runner output).'
echo 'HTTPS panel self-check passed. Menu reload is pending; its verified/rolled-back result will be in the panel access status.'

if [ "$ROLE" = hetzner ]; then
 echo 'Hetzner Console → Firewall → Inbound: TCP 8825 ekleyin. Yalnız Tailscale erişiminde dış port gerekmez.'
fi
