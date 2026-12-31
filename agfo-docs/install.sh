#!/usr/bin/env bash
# AGFO Belgeler (agfo-docs) installer - Netcup. Idempotent; keeps password, token, AI key, sessions and documents.
set -euo pipefail
APP_VERSION="1.1.0"
SLUG="agfo-docs"
APP="/opt/$SLUG"
STATE="/var/lib/agfo/docs"
PORT="${AGFO_DOCS_PORT:-8834}"
BIND="${AGFO_DOCS_BIND:-62.83.69.214}"
HOST="${AGFO_DOCS_HOST:-agfocert.net}"
CERT="${AGFO_DOCS_CERT:-/usr/local/lscp/conf/cert.pem}"
KEY="${AGFO_DOCS_KEY:-/usr/local/lscp/conf/key.pem}"
AIM_URL="${AGFO_DOCS_AIM_URL:-}"
PANEL_DIR="${AGFO_DOCS_PANEL_DIR:-/home/panel.agfo.tr/public_html}"
PANEL_URL="${AGFO_DOCS_PANEL_URL:-https://panel.agfo.tr}"
CP="/usr/local/CyberCP/baseTemplate"
TAG="$CP/templatetags/agfo_docs_menu.py"
TPL="$CP/templates/baseTemplate/index.html"
MIRROR_DIR="/var/lib/agfo/docs-menu"
MANIFEST="/var/lib/agfo/installed/$SLUG.json"
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
say(){ printf '%s\n' "$*"; }
[ "$(id -u)" = 0 ] || { say "root gerekli"; exit 1; }
[ "$(cat "$SRC/VERSION")" = "$APP_VERSION" ] || { say "VERSION uyusmuyor"; exit 1; }
for f in app/docs.py app/actions.json app/static/index.html app/static/app.js app/static/app.css app/static/vendor/superdoc/superdoc.min.js; do
  [ -f "$SRC/$f" ] || { say "eksik: $f"; exit 1; }
done
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' || { say "Python 3.8+ gerekli"; exit 1; }
if ss -ltn "( sport = :$PORT )" | grep -q LISTEN && ! systemctl is-active -q $SLUG.service; then say "port $PORT dolu"; exit 1; fi
[ -f "$CERT" ] && [ -f "$KEY" ] || { say "sertifika bulunamadi: $CERT"; exit 1; }

install -d -m 0700 "$STATE" "$STATE/files" "$STATE/versions" "$STATE/trash"
# Application files are replaced as a whole; documents and settings live in /var/lib/agfo/docs.
rm -rf /opt/agfo-docs.new
cp -a "$SRC/app" /opt/agfo-docs.new
install -m 0644 "$SRC/VERSION" /opt/agfo-docs.new/VERSION
find /opt/agfo-docs.new -name '__pycache__' -prune -exec rm -rf {} +
chown -R root:root /opt/agfo-docs.new
find /opt/agfo-docs.new -type d -exec chmod 0755 {} +
find /opt/agfo-docs.new -type f -exec chmod 0644 {} +
rm -rf /opt/agfo-docs
mv /opt/agfo-docs.new /opt/agfo-docs

python3 - "$STATE" "$PORT" "$BIND" "$HOST" "$CERT" "$KEY" "$AIM_URL" <<'PY'
import json, os, secrets, hashlib, sys
state, port, bind, host, cert, key, aim_url = sys.argv[1:]
p = os.path.join(state, "panel-config.json")
c = json.load(open(p)) if os.path.exists(p) else {}
if not c.get("password_hash"):
    pw = secrets.token_urlsafe(14)
    c["salt"] = secrets.token_hex(16)
    c["password_hash"] = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(c["salt"]), 200000).hex()
    fd = os.open(os.path.join(state, "panel-initial-password"), os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, (pw + "\n").encode()); os.close(fd)
c.setdefault("auth", {"token_login": True, "login_token": secrets.token_urlsafe(32)})
c.update(port=int(port), bind=bind, cert=cert, key=key, public_url="https://%s:%s/" % (host, port))
c.setdefault("allow_ips", [])
c.setdefault("aim", {})
if aim_url:
    c["aim"]["url"] = aim_url.rstrip("/")
c["aim"].setdefault("url", "https://agfo.app")
fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, json.dumps(c, indent=2, ensure_ascii=False).encode()); os.close(fd); os.replace(p + ".tmp", p)
PY

# --- AGFO Panel AI engine: app key issued by the panel itself (kept on reinstall)
PANEL_STATE="yok"
HAS_PANEL_KEY="$(python3 -c 'import json,sys; c=json.load(open(sys.argv[1])); print(1 if (c.get("panel") or {}).get("key") else 0)' "$STATE/panel-config.json")"
if [ "$HAS_PANEL_KEY" = 1 ]; then
  PANEL_STATE="bagli"
elif [ -f "$PANEL_DIR/artisan" ]; then
  P_OWNER="$(stat -c %U "$PANEL_DIR/artisan")"
  P_PHP="$(ls -d /usr/local/lsws/lsphp*/bin/php 2>/dev/null | sort -V | tail -1)"
  [ -n "$P_PHP" ] || P_PHP="$(command -v php || true)"
  P_KEY=""
  if [ -n "$P_PHP" ] && [ -n "$P_OWNER" ] && [ "$P_OWNER" != root ]; then
    P_KEY="$(cd "$PANEL_DIR" && runuser -u "$P_OWNER" -- "$P_PHP" artisan ai-keys app "AGFO Belgeler" 2>/dev/null | grep -Eo '^agfoap\.[a-f0-9]{10}\.[a-f0-9]{48}$' | tail -1 || true)"
  fi
  if [ -n "$P_KEY" ]; then
    printf '%s' "$P_KEY" | python3 -c '
import json, os, sys
p, url = sys.argv[1], sys.argv[2]
c = json.load(open(p))
c.setdefault("panel", {}).update(url=url, key=sys.stdin.read().strip(), local=True)
fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, json.dumps(c, indent=2, ensure_ascii=False).encode()); os.close(fd); os.replace(p + ".tmp", p)' "$STATE/panel-config.json" "$PANEL_URL"
    PANEL_STATE="bagli (yeni anahtar)"
  else
    PANEL_STATE="anahtar alinamadi"
  fi
  unset P_KEY
fi

cat > /etc/systemd/system/$SLUG.service <<U
[Unit]
Description=AGFO Belgeler (agfo-docs)
After=network-online.target
[Service]
Environment=AGFO_DOCS_STATE=$STATE
ExecStart=/usr/bin/python3 $APP/docs.py serve
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full
ReadWritePaths=$STATE
[Install]
WantedBy=multi-user.target
U
systemctl daemon-reload
systemctl enable -q $SLUG.service
systemctl restart $SLUG.service

FW_VIA="none"
if [ "${AGFO_DOCS_OPEN_PORT:-1}" = 1 ]; then
  if systemctl is-active -q firewalld; then
    firewall-cmd -q --zone=public --add-port=$PORT/tcp || true
    firewall-cmd -q --permanent --zone=public --add-port=$PORT/tcp || true
    FW_VIA="firewalld"
  elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
    ufw allow $PORT/tcp >/dev/null || true
    FW_VIA="ufw"
  fi
fi

# --- CyberPanel menu (administrator-only template tag, same pattern as WP Control Center)
MENU_OK=0
if [ -f "$TPL" ] && [ -d "$CP" ]; then
  install -d -m 0755 "$CP/templatetags"
  [ -f "$CP/templatetags/__init__.py" ] || : > "$CP/templatetags/__init__.py"
  cat > "$TAG" <<'PY'
"""AGFO Belgeler: administrator-only menu URL."""
import json, os, re, stat
from urllib.parse import urlencode, urlsplit, urlunsplit
from django import template
from plogical.acl import ACLManager
register = template.Library()
CONFIG = '/var/lib/agfo/docs/panel-config.json'
MIRROR = '/var/lib/agfo/docs-menu/access.json'

@register.simple_tag(takes_context=True)
def agfo_docs_menu_url(context):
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
  if python3 - "$TPL" <<'PY'
import os, re, shutil, sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
block = """<!-- agfo-menu:agfo-docs:start -->
{% load agfo_docs_menu %}
{% agfo_docs_menu_url as agfo_docs_entry_url %}
{% if agfo_docs_entry_url %}
        <a target="_blank" rel="noopener noreferrer" href="{{ agfo_docs_entry_url }}" class="menu-item">
            <div class="icon-wrapper"><i class="fas fa-file-word"></i></div>
            <span>AGFO Belgeler</span>
        </a>
{% endif %}
<!-- agfo-menu:agfo-docs:end -->"""
t = re.sub(r"\n?<!-- agfo-menu:agfo-docs:start -->.*?<!-- agfo-menu:agfo-docs:end -->", "", t, flags=re.S)
for anchor in ("<!-- agfo-menu:agfo-deploy-center:end -->", "<!-- agfo-menu:agfo-domain-manager:end -->"):
    if anchor in t:
        t = t.replace(anchor, anchor + "\n" + block, 1)
        break
else:
    if "<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->" not in t:
        sys.exit(3)
    t = t.replace("<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->", block + "\n<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->", 1)
open(p + ".tmp", "w", encoding="utf-8").write(t)
shutil.copymode(p, p + ".tmp")
st = os.stat(p); os.chown(p + ".tmp", st.st_uid, st.st_gid)
os.replace(p + ".tmp", p)
PY
  then
    MENU_OK=1
    install -d -m 0755 /var/lib/agfo/menu.d
    cat > /var/lib/agfo/menu.d/$SLUG.json <<J
{"slug":"$SLUG","label":"AGFO Belgeler","icon":"fa-file-word","order":62,"url_from":"$STATE/panel-config.json","token_param":true,"target":"blank","template_tag":"$TAG","template":"$TPL","auth_scope":"cyberpanel-admin"}
J
    systemctl restart --no-block lscpd || true
  else
    say "menu: sablonda baglanti noktasi bulunamadi, menu eklenmedi"
    rm -f "$TAG"
  fi
fi

# --- package archive on server
PKG_DIR="/var/lib/agfo/packages/$SLUG"
install -d -m 0700 "$PKG_DIR"
if [ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ]; then cp -f "$AGFO_PKG_ZIP" "$PKG_DIR/$SLUG-$APP_VERSION.zip"; else
  (cd "$SRC" && zip -qr "$PKG_DIR/$SLUG-$APP_VERSION.zip" . -x '*__pycache__*' '*.pyc') || true
fi

python3 - "$MANIFEST" "$APP_VERSION" "$PORT" "$FW_VIA" "$MENU_OK" <<'PY'
import json, os, sys, time
p, ver, port, via, menu = sys.argv[1:]
os.makedirs(os.path.dirname(p), exist_ok=True)
m = {"slug": "agfo-docs", "version": ver, "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "server": "netcup",
     "paths": ["/opt/agfo-docs"], "state": "/var/lib/agfo/docs",
     "units": ["agfo-docs.service"], "ports": [{"port": int(port), "via": via, "zone": "public"}] if via != "none" else [],
     "files_added": ["/etc/systemd/system/agfo-docs.service"]
       + (["/usr/local/CyberCP/baseTemplate/templatetags/agfo_docs_menu.py", "/var/lib/agfo/menu.d/agfo-docs.json",
           "/var/lib/agfo/docs-menu/access.json"] if menu == "1" else []),
     "directories_added": ["/var/lib/agfo/docs-menu"] if menu == "1" else [],
     "files_patched": [{"path": "/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html", "marker": "agfo-menu:agfo-docs"}] if menu == "1" else [],
     "menu": "/var/lib/agfo/menu.d/agfo-docs.json", "packages": [], "cron": [], "users": [], "shared": []}
fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
os.write(fd, json.dumps(m, indent=2).encode()); os.close(fd); os.replace(p + ".tmp", p)
PY

sleep 1
if systemctl is-active -q $SLUG.service; then say "servis: calisiyor"; else say "servis: BASARISIZ"; journalctl -u $SLUG -n 20 --no-pager; exit 1; fi
say "AGFO Belgeler $APP_VERSION kuruldu: https://$HOST:$PORT/  (menu: $([ $MENU_OK = 1 ] && echo var || echo yok), port: $FW_VIA)"
[ -f "$STATE/panel-initial-password" ] && say "Ilk sifre: $(cat "$STATE/panel-initial-password")  (Ayarlar'dan degistirince silinir)"
say "AGFO Panel AI: $PANEL_STATE"
if [ -s /opt/agfo-firewall-ai/config/providers.json ] && grep -q '"agfo_aim"' /opt/agfo-firewall-ai/config/providers.json; then
  say "AI Manager (ses): Firewall AI baglantisi"
fi
