#!/usr/bin/env bash
# AGFO Deploy Center installer (Netcup). Idempotent; keeps panel config, archive and jobs.
set -euo pipefail
APP_VERSION="2.19.0"
SLUG="agfo-deploy-center"
APP="/opt/$SLUG"
STATE="/var/lib/agfo/deploy-center"
PORT="${AGFO_DC_PORT:-8829}"
BIND="${AGFO_DC_BIND:-62.83.69.214}"
HOST="${AGFO_DC_HOST:-agfocert.net}"
CERT="${AGFO_DC_CERT:-/usr/local/lscp/conf/cert.pem}"
KEY="${AGFO_DC_KEY:-/usr/local/lscp/conf/key.pem}"
CP="/usr/local/CyberCP/baseTemplate"
TAG="$CP/templatetags/agfo_dc_menu.py"
TPL="$CP/templates/baseTemplate/index.html"
MIRROR_DIR="/var/lib/agfo/deploy-center-menu"
MANIFEST="/var/lib/agfo/installed/$SLUG.json"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
[ "$(id -u)" = 0 ] || { echo "root gerekli"; exit 1; }
for f in agent.py dc.py panel.py VERSION; do [ -f "$SRC/$f" ] || { echo "eksik: $f"; exit 1; }; done
[ "$(cat "$SRC/VERSION")" = "$APP_VERSION" ] || { echo "VERSION uyuşmuyor"; exit 1; }
command -v git >/dev/null || { echo "git gerekli"; exit 1; }
if ss -ltn "( sport = :$PORT )" | grep -q LISTEN && ! systemctl is-active -q $SLUG.service; then echo "port $PORT dolu"; exit 1; fi

install -d -m 0755 "$APP"
install -d -m 0700 "$STATE" "$STATE/jobs" "$STATE/archive" "$STATE/guard"
[ -n "${AGFO_GUARD_FILE:-}" ] && install -m 0600 "$AGFO_GUARD_FILE" "$STATE/guard/agfo-tsl.php"
for f in agent.py dc.py panel.py VERSION; do install -m 0700 "$SRC/$f" "$APP/$f"; done
rm -rf "$APP/__pycache__"
cat > /usr/local/bin/agfo-deploy <<W
#!/bin/sh
exec /usr/bin/python3 $APP/dc.py "\$@"
W
chmod 0755 /usr/local/bin/agfo-deploy

python3 - "$STATE" "$PORT" "$BIND" "$HOST" "$CERT" "$KEY" <<'PY'
import json, os, secrets, hashlib, sys
state, port, bind, host, cert, key = sys.argv[1:]
p = os.path.join(state, "panel-config.json")
c = {}
if os.path.exists(p):
    c = json.load(open(p))
if not c.get("password_hash"):
    pw = secrets.token_urlsafe(14)
    c["salt"] = secrets.token_hex(16)
    c["password_hash"] = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(c["salt"]), 200000).hex()
    fd = os.open(os.path.join(state, "panel-initial-password"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, (pw + "\n").encode()); os.close(fd)
c.setdefault("auth", {"token_login": True, "login_token": secrets.token_urlsafe(32)})
c.update(port=int(port), bind=bind, cert=cert, key=key, public_url="https://%s:%s/" % (host, port))
c.setdefault("allow_ips", [])
# 2.6.0: loopback API for AGFO Panel. Only the hash stays here; the key is written once for the panel.
if not (c.get("local_api") or {}).get("key_sha256"):
    k = secrets.token_urlsafe(48)
    c["local_api"] = {"port": 18829, "key_sha256": hashlib.sha256(k.encode()).hexdigest()}
    fd = os.open(os.path.join(state, "local-api-key"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, k.encode()); os.close(fd)
fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, json.dumps(c, indent=2).encode()); os.close(fd); os.replace(p + ".tmp", p)
cfg = os.path.join(state, "config.json")
if not os.path.exists(cfg):
    fd = os.open(cfg, os.O_WRONLY | os.O_CREAT, 0o600)
    os.write(fd, json.dumps({"canary": "agfo.dev", "servers": {"netcup": {"kind": "local"}, "hetzner": {"kind": "ssh", "cmd_file": "/root/hz.sh"}}}, indent=2).encode()); os.close(fd)
PY

# WP yedek motoru (AGFO WordPress Backup ile aynı betik): eskiyse yenilenir.
if ! cmp -s "$SRC/sbin/agfo-wpbackupctl" /usr/local/sbin/agfo-wpbackupctl; then
  install -o root -g root -m 0755 "$SRC/sbin/agfo-wpbackupctl" /usr/local/sbin/agfo-wpbackupctl
fi
install -d -m 0750 /var/lib/agfo-wpbackup /var/lib/agfo-wpbackup/logs /var/lib/agfo-wpbackup/jobs
install -d -m 0750 /var/backups/agfo-wordpress

cat > /etc/systemd/system/$SLUG.service <<U
[Unit]
Description=AGFO WP Control Center panel
After=network-online.target
[Service]
ExecStart=/usr/bin/python3 $APP/dc.py serve
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
systemctl enable -q $SLUG.service
systemctl restart $SLUG.service

FW_VIA="none"
# 2.6.0: the port is reached through the web server proxy; it is opened to the outside only on request.
if [ "${AGFO_DC_OPEN_PORT:-0}" = 1 ] && systemctl is-active -q firewalld; then
  firewall-cmd -q --zone=public --add-port=$PORT/tcp || true
  firewall-cmd -q --permanent --zone=public --add-port=$PORT/tcp || true
  FW_VIA="firewalld"
fi

# --- CyberPanel menu (admin-only template tag, same pattern as Domain Manager)
MENU_OK=0
if [ -f "$TPL" ] && [ -d "$CP" ]; then
  install -d -m 0755 "$CP/templatetags"
  [ -f "$CP/templatetags/__init__.py" ] || : > "$CP/templatetags/__init__.py"
  cat > "$TAG" <<'PY'
"""AGFO Deploy Center: administrator-only menu URL."""
import json, os, re, stat
from urllib.parse import urlencode, urlsplit, urlunsplit
from django import template
from plogical.acl import ACLManager
register = template.Library()
CONFIG = '/var/lib/agfo/deploy-center/panel-config.json'
MIRROR = '/var/lib/agfo/deploy-center-menu/access.json'

@register.simple_tag(takes_context=True)
def agfo_dc_menu_url(context):
    try:
        request = context.get('request')
        if request is None:
            return ''
        user_id = request.session.get('userID')
        if isinstance(user_id, bool) or not str(user_id).isdigit() or int(user_id) <= 0:
            return ''
        acl = ACLManager.loadedACL(int(user_id))
        if not isinstance(acl, dict) or type(acl.get('admin')) is not int or acl['admin'] != 1:
            return ''
        uid = os.geteuid()
        source = CONFIG
        if uid != 0:
            parent = os.lstat(os.path.dirname(MIRROR))
            if not stat.S_ISDIR(parent.st_mode) or parent.st_uid != 0 or parent.st_mode & 0o022:
                return ''
            source = MIRROR
        fd = os.open(source, os.O_RDONLY | os.O_NOFOLLOW)
        with os.fdopen(fd, 'r') as handle:
            st = os.fstat(handle.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_uid != uid or st.st_mode & 0o077:
                return ''
            cfg = json.load(handle)
        parsed = urlsplit(cfg.get('public_url', ''))
        if parsed.scheme != 'https' or not parsed.hostname or parsed.username or parsed.path not in ('', '/'):
            return ''
        base = urlunsplit(('https', parsed.netloc, '/', '', ''))
        auth = cfg.get('auth', {})
        token = auth.get('login_token') if isinstance(auth, dict) else None
        if auth.get('token_login') is not True or not isinstance(token, str) or re.fullmatch(r'[A-Za-z0-9_-]{32,256}', token) is None:
            return base
        return base + '?' + urlencode({'token': token})
    except Exception:
        return ''
PY
  chmod 0644 "$TAG"
  install -d -m 0711 -o root "$MIRROR_DIR"
  python3 - "$STATE/panel-config.json" "$MIRROR_DIR/access.json" <<'PY'
import json, os, pwd, sys
c = json.load(open(sys.argv[1]))
m = {"public_url": c["public_url"], "port": c["port"], "auth": c["auth"]}
fd = os.open(sys.argv[2] + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, json.dumps(m, indent=2).encode()); os.close(fd)
try:
    u = pwd.getpwnam("cyberpanel"); os.chown(sys.argv[2] + ".tmp", u.pw_uid, u.pw_gid)
except KeyError:
    pass
os.replace(sys.argv[2] + ".tmp", sys.argv[2])
PY
  python3 - "$TPL" <<'PY'
import re, sys, shutil, time
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
block = """<!-- agfo-menu:agfo-deploy-center:start -->
{% load agfo_dc_menu %}
{% agfo_dc_menu_url as agfo_dc_entry_url %}
{% if agfo_dc_entry_url %}
        <a target="_blank" rel="noopener noreferrer" href="{{ agfo_dc_entry_url }}" class="menu-item">
            <div class="icon-wrapper"><i class="fas fa-rocket"></i></div>
            <span>AGFO WP Control Center</span>
        </a>
{% endif %}
<!-- agfo-menu:agfo-deploy-center:end -->"""
t = re.sub(r"\n?<!-- agfo-menu:agfo-deploy-center:start -->.*?<!-- agfo-menu:agfo-deploy-center:end -->", "", t, flags=re.S)
anchor = "<!-- agfo-menu:agfo-domain-manager:end -->"
if anchor in t:
    t = t.replace(anchor, anchor + "\n" + block, 1)
elif "<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->" in t:
    t = t.replace("<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->", block + "\n<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->", 1)
else:
    sys.exit(3)
open(p + ".tmp", "w", encoding="utf-8").write(t)
shutil.copymode(p, p + ".tmp")
import os; st = os.stat(p); os.chown(p + ".tmp", st.st_uid, st.st_gid)
os.replace(p + ".tmp", p)
PY
  MENU_OK=1
  install -d -m 0755 /var/lib/agfo/menu.d
  cat > /var/lib/agfo/menu.d/$SLUG.json <<J
{"slug":"$SLUG","label":"AGFO WP Control Center","icon":"fa-rocket","order":61,"url_from":"$STATE/panel-config.json","token_param":true,"target":"blank","template_tag":"$TAG","template":"$TPL","auth_scope":"cyberpanel-admin"}
J
  systemctl restart --no-block lscpd || true
fi

# --- package archive on server
PKG_DIR="/var/lib/agfo/packages/$SLUG"
install -d -m 0700 "$PKG_DIR"
if [ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ]; then cp -f "$AGFO_PKG_ZIP" "$PKG_DIR/"; else
  (cd "$SRC/.." && zip -qr "$PKG_DIR/$SLUG-$APP_VERSION.zip" "$(basename "$SRC")" -x '*/__pycache__/*') || true
fi

python3 - "$MANIFEST" "$APP_VERSION" "$PORT" "$FW_VIA" "$MENU_OK" <<'PY'
import json, os, sys, time
p, ver, port, via, menu = sys.argv[1:]
os.makedirs(os.path.dirname(p), exist_ok=True)
m = {"slug": "agfo-deploy-center", "version": ver, "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "server": "netcup",
     "paths": ["/opt/agfo-deploy-center"], "state": "/var/lib/agfo/deploy-center",
     "units": ["agfo-deploy-center.service"], "ports": [{"port": int(port), "via": via, "zone": "public"}] if via != "none" else [],
     "files_added": ["/usr/local/bin/agfo-deploy", "/etc/systemd/system/agfo-deploy-center.service"]
       + (["/usr/local/CyberCP/baseTemplate/templatetags/agfo_dc_menu.py", "/var/lib/agfo/menu.d/agfo-deploy-center.json", "/var/lib/agfo/deploy-center-menu/access.json"] if menu == "1" else []),
     "directories_added": ["/var/lib/agfo/deploy-center-menu"] if menu == "1" else [],
     "files_patched": [{"path": "/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html", "marker": "agfo-menu:agfo-deploy-center"}] if menu == "1" else [],
     "remote": {"hetzner": ["/opt/agfo-deploy-center-agent", "/var/lib/agfo/deploy-center-agent"]},
     "menu": "/var/lib/agfo/menu.d/agfo-deploy-center.json", "packages": [], "shared": []}
open(p, "w").write(json.dumps(m, indent=2))
os.chmod(p, 0o600)
PY

sleep 1
systemctl is-active -q $SLUG.service && echo "servis: çalışıyor" || { echo "servis: BAŞARISIZ"; journalctl -u $SLUG -n 20 --no-pager; exit 1; }
echo "AGFO WP Control Center $APP_VERSION kuruldu: https://$HOST:$PORT/  (menü: $([ $MENU_OK = 1 ] && echo var || echo yok))"
[ -f "$STATE/panel-initial-password" ] && echo "İlk şifre: $STATE/panel-initial-password"
echo "Sonraki adım: agfo-deploy scan"
