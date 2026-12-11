#!/bin/bash
# AGFO Remote — MeshCentral tabanli uzaktan yonetim (Windows PC'ler):
# ekran kontrolu, dosya transferi, uzak PowerShell/CMD, envanter.
# Hedef: Netcup (agfocert.net). Idempotent; ayarlar ve MeshCentral verisi korunur.
#
# Ortam degiskenleri (hepsi istege bagli):
#   AGFO_RMT_PORT=8831           dis port (web paneli + ajan baglantisi)
#   AGFO_RMT_HOST=agfocert.net   panel ve ajanlarin baglanacagi alan adi
#   AGFO_RMT_CERT / AGFO_RMT_KEY sertifika dosyalari (verilmezse LE / CyberPanel sertifikasi)
#   AGFO_RMT_ALLOW_IPS=1.2.3.4   panele giris yapabilecek IP'ler (virgulle; ajanlari etkilemez)
#   AGFO_RMT_NODE_MAJOR=24       Node.js LTS ana surumu (>=22.21 gerekli)
#   AGFO_RMT_MC_VERSION=1.3.2    MeshCentral surumu (verilmezse npm'deki en yeni)
#   AGFO_RMT_ADMIN_EMAIL=...     ilk yonetici hesabinin e-postasi
set -euo pipefail
APP_VERSION="1.0.2"
SLUG="agfo-remote"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR=/opt/agfo-remote
CFG="$DIR/config"
MC="$DIR/mc"
DATA="$MC/meshcentral-data"
PORT="${AGFO_RMT_PORT:-8831}"
HOST="${AGFO_RMT_HOST:-agfocert.net}"
NODE_MAJOR="${AGFO_RMT_NODE_MAJOR:-24}"
CP=/usr/local/CyberCP/baseTemplate
TPL="$CP/templates/baseTemplate/index.html"
TAG="$CP/templatetags/agfo_remote_menu.py"
MIRROR_DIR=/var/lib/agfo/remote-menu
MANIFEST="/var/lib/agfo/installed/$SLUG.json"
CRED=/root/agfo-remote-credentials.txt
TS="$(date +%Y%m%d-%H%M%S)"
say() { echo "[$SLUG] $*"; }
die() { echo "[$SLUG] HATA: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "root gerekli"
[ -d /usr/local/CyberCP ] || die "CyberPanel yok"
for c in python3 curl tar sha256sum runuser; do command -v "$c" >/dev/null || die "$c yok"; done
[ "$(tr -d '[:space:]' < "$HERE/VERSION")" = "$APP_VERSION" ] || die "VERSION ile APP_VERSION uyusmuyor"
if ss -ltn "( sport = :$PORT )" 2>/dev/null | grep -q LISTEN && ! systemctl is-active -q "$SLUG"; then die "port $PORT dolu"; fi
case "$(uname -m)" in
  x86_64) NARCH=linux-x64 ;;
  aarch64) NARCH=linux-arm64 ;;
  *) die "desteklenmeyen mimari: $(uname -m)" ;;
esac
umask 022
say "$APP_VERSION kurulumu basliyor (port $PORT, $HOST)"

# --- kullanici ve dizinler ---
id agfo-remote >/dev/null 2>&1 || useradd --system --home-dir "$DIR" --shell /usr/sbin/nologin agfo-remote
install -d -m 0755 "$DIR" "$DIR/app" /var/lib/agfo/installed "/var/lib/agfo/packages/$SLUG"
install -d -m 0700 "$CFG"
install -d -m 0750 -o agfo-remote -g agfo-remote "$MC" "$DATA"
cp -a "$HERE/app/." "$DIR/app/"
cp -a "$HERE/VERSION" "$HERE/uninstall.sh" "$HERE/README.md" "$DIR/"
chown -R root:root "$DIR/app"; chmod 755 "$DIR/app"; chmod 0644 "$DIR/app/"*

# --- Node.js (kendi dizininde; sistem paketi kurulmaz) ---
NODE_VER="$(curl -fsSL https://nodejs.org/dist/index.json | python3 -c "
import json,sys
m='v$NODE_MAJOR.'
for r in json.load(sys.stdin):
    if r['version'].startswith(m) and r.get('lts'):
        print(r['version']); break
")" || true
[ -n "$NODE_VER" ] || die "Node.js $NODE_MAJOR LTS surumu bulunamadi (nodejs.org erisimi?)"
CUR_NODE="$(cat "$DIR/node/.agfo-node-version" 2>/dev/null || true)"
if [ "$CUR_NODE" != "$NODE_VER" ]; then
  TMP="$(mktemp -d)"
  F="node-$NODE_VER-$NARCH.tar.gz"
  say "Node.js $NODE_VER indiriliyor"
  curl -fsSL -o "$TMP/$F" "https://nodejs.org/dist/$NODE_VER/$F" || die "Node.js indirilemedi"
  curl -fsSL -o "$TMP/SHASUMS256.txt" "https://nodejs.org/dist/$NODE_VER/SHASUMS256.txt" || die "SHASUMS256 indirilemedi"
  ( cd "$TMP" && grep " $F\$" SHASUMS256.txt | sha256sum -c --quiet - ) || die "Node.js sha256 tutmuyor"
  tar xzf "$TMP/$F" -C "$TMP"
  rm -rf "$DIR/node.new"; mv "$TMP/node-$NODE_VER-$NARCH" "$DIR/node.new"
  echo "$NODE_VER" > "$DIR/node.new/.agfo-node-version"
  rm -rf "$DIR/node"; mv "$DIR/node.new" "$DIR/node"
  rm -rf "${TMP:?}"
fi
chown -R root:root "$DIR/node"
NODE="$DIR/node/bin/node"
NPM="$DIR/node/bin/npm"
# npm ve MeshCentral yazilabilir bir ev dizini ister: HOME ve npm onbellegi agfo-remote'a ait $MC altinda
asuser() { runuser -u agfo-remote -- env HOME="$MC" npm_config_cache="$MC/.npm" npm_config_update_notifier=false PATH="$DIR/node/bin:/usr/bin:/bin" "$@"; }

# --- MeshCentral ---
MC_VER="${AGFO_RMT_MC_VERSION:-}"
if [ -z "$MC_VER" ]; then
  MC_VER="$(curl -fsSL https://registry.npmjs.org/meshcentral/latest | python3 -c "import json,sys;print(json.load(sys.stdin)['version'])" 2>/dev/null || true)"
fi
if [ -z "$MC_VER" ]; then
  NPMERR="$(asuser "$NPM" view meshcentral version 2>&1)" && MC_VER="$NPMERR" || say "npm: $(echo "$NPMERR" | tail -3)"
fi
[ -n "$MC_VER" ] || die "MeshCentral surumu okunamadi (registry.npmjs.org erisimi?)"
CUR_MC="$(python3 -c "import json;print(json.load(open('$MC/node_modules/meshcentral/package.json'))['version'])" 2>/dev/null || true)"
systemctl stop "$SLUG" >/dev/null 2>&1 || true
if [ "$CUR_MC" != "$MC_VER" ]; then
  say "MeshCentral $MC_VER kuruluyor (onceki: ${CUR_MC:-yok})"
  ( cd "$MC" && asuser "$NPM" install --no-audit --no-fund --omit=dev "meshcentral@$MC_VER" > "$CFG/npm-install.log" 2>&1 ) || { tail -20 "$CFG/npm-install.log"; die "npm install meshcentral basarisiz"; }
fi

# --- sertifika ---
CERT="${AGFO_RMT_CERT:-}"; KEY="${AGFO_RMT_KEY:-}"
if [ -z "$CERT" ]; then
  if [ -f "/etc/letsencrypt/live/$HOST/fullchain.pem" ]; then
    CERT="/etc/letsencrypt/live/$HOST/fullchain.pem"; KEY="/etc/letsencrypt/live/$HOST/privkey.pem"
  else
    CERT=/usr/local/lscp/conf/cert.pem; KEY=/usr/local/lscp/conf/key.pem
  fi
fi
[ -f "$CERT" ] && [ -f "$KEY" ] || die "sertifika bulunamadi: $CERT"
if command -v openssl >/dev/null && ! openssl x509 -in "$CERT" -noout -checkhost "$HOST" 2>/dev/null | grep -q "does match"; then
  say "UYARI: $CERT, $HOST adini kapsamiyor; ajanlar ve tarayici uyari verebilir"
fi

# --- ayarlar ---
PUBLIC_URL="$(python3 "$DIR/app/mkconfig.py" "$CFG/config.json" "$DATA/config.json" "$HOST" "$PORT" "$CERT" "$KEY")"
chown agfo-remote:agfo-remote "$DATA/config.json"
install -m 0644 -o agfo-remote -g agfo-remote "$CERT" "$DATA/webserver-cert-public.crt"
install -m 0600 -o agfo-remote -g agfo-remote "$KEY" "$DATA/webserver-cert-private.key"

# --- ilk yonetici (yalnizca ilk kurulumda) ---
NEWPW=""
if [ ! -f "$CFG/admin-created" ]; then
  NEWPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(18))")"
  say "ilk yonetici hesabi olusturuluyor (ilk calistirmada MeshCentral modulleri iner, birkac dakika surebilir)"
  ( cd "$MC" && asuser timeout 900 \
      "$NODE" node_modules/meshcentral --createaccount admin --pass "$NEWPW" \
      --email "${AGFO_RMT_ADMIN_EMAIL:-admin@agfocert.net}" --name "AGFO Admin" ) || die "yonetici hesabi olusturulamadi"
  ( cd "$MC" && asuser timeout 300 \
      "$NODE" node_modules/meshcentral --adminaccount admin ) || die "yonetici yetkisi verilemedi"
  date -Iseconds > "$CFG/admin-created"; chmod 600 "$CFG/admin-created"
  { echo "AGFO Remote ($TS)"; echo "Kullanici: admin"; echo "Sifre    : $NEWPW"; echo "Ilk giriste 2FA (TOTP) kurulumu zorunludur."; } >> "$CRED"
  chmod 600 "$CRED"
fi
chown -R agfo-remote:agfo-remote "$MC"

# --- servisler ---
cp "$HERE/systemd/agfo-remote.service" "$HERE/systemd/agfo-remote-certwatch.service" "$HERE/systemd/agfo-remote-certwatch.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable "$SLUG" >/dev/null 2>&1
systemctl restart "$SLUG"
systemctl enable --now agfo-remote-certwatch.timer >/dev/null 2>&1
say "servis bekleniyor"
ok=0
for _ in $(seq 1 120); do
  code="$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:$PORT/health.ashx" || true)"
  [ "$code" = 200 ] && { ok=1; break; }
  systemctl is-active -q "$SLUG" || break
  sleep 3
done
[ "$ok" = 1 ] || { journalctl -u "$SLUG" -n 30 --no-pager; die "MeshCentral yanit vermiyor"; }

# --- port ---
VIA=""
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd -q --add-port="$PORT/tcp" || true
  firewall-cmd -q --permanent --add-port="$PORT/tcp" && VIA=firewalld
elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow "$PORT/tcp" >/dev/null && VIA=ufw
fi

# --- CyberPanel menusu (yalnizca CyberPanel yoneticisine gorunur) ---
MENU_OK=0
if [ -f "$TPL" ]; then
  install -d -m 0755 "$CP/templatetags"
  [ -f "$CP/templatetags/__init__.py" ] || : > "$CP/templatetags/__init__.py"
  install -m 0644 "$DIR/app/agfo_remote_menu.py" "$TAG"
  install -d -m 0711 -o root "$MIRROR_DIR"
  python3 - "$CFG/config.json" "$MIRROR_DIR/access.json" <<'PY'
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
import os, re, sys
p = sys.argv[1]
t = open(p, encoding="utf-8").read()
block = """<!-- agfo-menu:agfo-remote:start -->
{% load agfo_remote_menu %}
{% agfo_remote_menu_url as agfo_remote_entry_url %}
{% if agfo_remote_entry_url %}
        <a target="_blank" rel="noopener noreferrer" href="{{ agfo_remote_entry_url }}" class="menu-item">
            <div class="icon-wrapper"><i class="fas fa-desktop"></i></div>
            <span>AGFO Remote</span>
        </a>
{% endif %}
<!-- agfo-menu:agfo-remote:end -->"""
t = re.sub(r"\n?<!-- agfo-menu:agfo-remote:start -->.*?<!-- agfo-menu:agfo-remote:end -->", "", t, flags=re.S)
for anchor in ("<!-- agfo-menu:agfo-deploy-center:end -->", "<!-- agfo-menu:agfo-domain-manager:end -->"):
    if anchor in t:
        t = t.replace(anchor, anchor + "\n" + block, 1); break
else:
    if "<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->" in t:
        t = t.replace("<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->", block + "\n<!-- AGFO_ROOT_TERMINAL_MENU_V1 -->", 1)
    else:
        sys.exit(3)
st = os.stat(p)
open(p + ".tmp", "w", encoding="utf-8").write(t)
os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid)
os.replace(p + ".tmp", p)
PY
  then
    MENU_OK=1
    install -d -m 0755 /var/lib/agfo/menu.d
    cat > "/var/lib/agfo/menu.d/$SLUG.json" <<J
{"slug":"$SLUG","label":"AGFO Remote","icon":"fa-desktop","order":62,"url_from":"$CFG/config.json","token_param":true,"target":"blank","template_tag":"$TAG","template":"$TPL","auth_scope":"cyberpanel-admin"}
J
    systemctl restart --no-block lscpd || true
  else
    rm -f "$TAG"
    say "UYARI: menu sablonunda baglanti noktasi bulunamadi; menu girdisi eklenmedi"
  fi
fi

# --- paket arsivi ---
if [ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ]; then
  cp -f "$AGFO_PKG_ZIP" "/var/lib/agfo/packages/$SLUG/$SLUG-$APP_VERSION.zip"
elif command -v zip >/dev/null; then
  ( cd "$HERE" && zip -qr "/var/lib/agfo/packages/$SLUG/$SLUG-$APP_VERSION.zip" . -x '*__pycache__*' ) || true
fi

# --- manifest ---
python3 - "$MANIFEST" "$APP_VERSION" "$PORT" "$VIA" "$MENU_OK" "$NODE_VER" "$MC_VER" <<'PY'
import json, os, sys, datetime
p, ver, port, via, menu, nodev, mcv = sys.argv[1:8]
m = {"slug": "agfo-remote", "version": ver, "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
     "server": "netcup",
     "paths": ["/opt/agfo-remote"],
     "units": ["agfo-remote.service", "agfo-remote-certwatch.service", "agfo-remote-certwatch.timer"],
     "ports": [{"port": int(port), "via": via}] if via else [],
     "users": ["agfo-remote"],
     "files_added": ["/etc/systemd/system/agfo-remote.service", "/etc/systemd/system/agfo-remote-certwatch.service",
                     "/etc/systemd/system/agfo-remote-certwatch.timer", "/root/agfo-remote-credentials.txt"]
                    + (["/usr/local/CyberCP/baseTemplate/templatetags/agfo_remote_menu.py",
                        "/var/lib/agfo/menu.d/agfo-remote.json", "/var/lib/agfo/remote-menu/access.json"] if menu == "1" else []),
     "directories_added": ["/var/lib/agfo/remote-menu"] if menu == "1" else [],
     "files_patched": [{"path": "/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html",
                        "marker": "agfo-menu:agfo-remote"}] if menu == "1" else [],
     "packages": [], "cron": [],
     "menu": "/var/lib/agfo/menu.d/agfo-remote.json", "shared": [],
     "upstream": {"node": nodev, "meshcentral": mcv}}
os.makedirs(os.path.dirname(p), exist_ok=True)
open(p, "w").write(json.dumps(m, indent=1))
os.chmod(p, 0o600)
PY

echo "============================================================"
echo " AGFO Remote $APP_VERSION (MeshCentral $MC_VER, Node $NODE_VER)"
echo " Panel      : $PUBLIC_URL  (giris anahtari olmadan 404 doner)"
echo " Menu       : $([ $MENU_OK = 1 ] && echo 'CyberPanel -> AGFO Remote (yalnizca yonetici)' || echo 'eklenmedi')"
[ -n "$NEWPW" ] && echo " Ilk giris  : $CRED  (ilk giriste 2FA kurulumu zorunlu)"
[ -z "$VIA" ] && echo " UYARI: port $PORT sunucu icinde acilmadi (firewalld/ufw yok); dis guvenlik duvarinda TCP $PORT acin."
echo " Kaldirma   : bash /opt/agfo-remote/uninstall.sh"
echo "============================================================"
