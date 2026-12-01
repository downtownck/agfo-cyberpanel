#!/bin/bash
# AGFO Mail Gate: Purelymail anahtarını saklayan, alan adına göre sınırlı yerel servis.
# tty istemez; yeniden çalıştırılınca anahtar ve istemciler korunur.
set -euo pipefail
exec 2>&1
umask 022
APP_VERSION=1.0.0
SLUG=agfo-mail-gate
APP=/opt/$SLUG
STATE=/var/lib/agfo/mail-gate
MANIFEST=/var/lib/agfo/installed/$SLUG.json
UNIT=$SLUG.service
SVC_USER=agfo-mailgate
PORT=18127
SRC=$(cd -- "$(dirname -- "$0")" && pwd)

[ "$(id -u)" = 0 ] || { echo 'Root gerekli'; exit 1; }
[ "$(tr -d '[:space:]' < "$SRC/VERSION")" = "$APP_VERSION" ] || { echo 'VERSION uyuşmuyor'; exit 1; }
command -v python3 >/dev/null || { echo 'python3 yok'; exit 1; }
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3,8) else 1)' || { echo 'Python 3.8+ gerekli'; exit 1; }
command -v systemctl >/dev/null || { echo 'systemd yok'; exit 1; }
python3 -m py_compile "$SRC/gate.py"

if [ -e "$APP" ] && [ ! -f "$MANIFEST" ]; then echo "$APP mevcut ama bu kurulumun değil; dokunulmadı."; exit 1; fi
if [ ! -f "$MANIFEST" ] && ss -ltn "sport = :$PORT" | grep -q LISTEN; then echo "127.0.0.1:$PORT kullanımda"; exit 1; fi

USER_CREATED=false
if ! id "$SVC_USER" >/dev/null 2>&1; then
  useradd --system --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin "$SVC_USER"
  USER_CREATED=true
fi
if [ -f "$MANIFEST" ]; then
  USER_CREATED=$(python3 -c 'import json,sys; print(str(json.load(open(sys.argv[1])).get("user_created",False)).lower())' "$MANIFEST")
fi

install -d -m 0755 "$APP" /var/lib/agfo /var/lib/agfo/installed "/var/lib/agfo/packages/$SLUG"
install -d -m 0700 -o "$SVC_USER" -g "$SVC_USER" "$STATE"
install -m 0755 "$SRC/gate.py" "$APP/gate.py"
install -m 0644 "$SRC/VERSION" "$APP/VERSION"
install -m 0755 "$SRC/uninstall.sh" "$APP/uninstall.sh"
for f in README.md CHANGELOG.md; do [ -f "$SRC/$f" ] && install -m 0644 "$SRC/$f" "$APP/$f"; done
[ -f "$STATE/config.json" ] && chown "$SVC_USER:$SVC_USER" "$STATE/config.json" && chmod 0600 "$STATE/config.json"
[ -f "$STATE/audit.log" ] && chown "$SVC_USER:$SVC_USER" "$STATE/audit.log" && chmod 0600 "$STATE/audit.log"

cat > /usr/local/bin/$SLUG <<EOF
#!/bin/sh
exec python3 $APP/gate.py "\$@"
EOF
chmod 0755 /usr/local/bin/$SLUG

cat > /etc/systemd/system/$UNIT <<EOF
[Unit]
Description=AGFO Mail Gate (Purelymail, alan adına sınırlı yerel servis)
After=network-online.target
Wants=network-online.target

[Service]
User=$SVC_USER
Group=$SVC_USER
ExecStart=/usr/bin/python3 $APP/gate.py serve
Restart=on-failure
RestartSec=3
UMask=0077
NoNewPrivileges=yes
PrivateTmp=yes
PrivateDevices=yes
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$STATE
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
LockPersonality=yes
MemoryDenyWriteExecute=yes
RestrictSUIDSGID=yes

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable "$UNIT" >/dev/null
systemctl restart "$UNIT"
for i in 1 2 3 4 5 6 7 8 9 10; do
  if python3 "$APP/gate.py" status >/dev/null 2>&1; then break; fi; sleep 1
done
python3 "$APP/gate.py" status

python3 - "$MANIFEST" "$APP_VERSION" "$USER_CREATED" <<'PY'
import json, sys, time, os
path, version, created = sys.argv[1], sys.argv[2], sys.argv[3] == "true"
old = json.load(open(path)) if os.path.exists(path) else {}
srv = "unknown"
try:
    srv = json.load(open("/var/lib/agfo/server.json")).get("server", "unknown")
except Exception:
    host = os.uname().nodename
    srv = "hetzner" if os.path.isdir("/home/agfo.app") else ("netcup" if os.path.isdir("/home/agfocert.net") else "unknown")
old.update({
    "slug": "agfo-mail-gate", "version": version, "server": srv,
    "installed_at": old.get("installed_at") or time.strftime("%Y-%m-%d %H:%M:%S"),
    "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
    "paths": ["/opt/agfo-mail-gate", "/usr/local/bin/agfo-mail-gate"],
    "state": "/var/lib/agfo/mail-gate",
    "units": ["agfo-mail-gate.service"],
    "files_added": ["/etc/systemd/system/agfo-mail-gate.service"],
    "ports": [{"port": 18127, "bind": "127.0.0.1", "via": "none"}],
    "users": ["agfo-mailgate"] if created else [],
    "user_created": created,
    "packages": [], "cron": [], "menu": None, "shared": [],
})
json.dump(old, open(path, "w"), indent=2)
PY

# Sunucu arşivi: kurulan sürümün ZIP kopyası (kaldırmada silinmez).
ZIP="/var/lib/agfo/packages/$SLUG/$SLUG-$APP_VERSION.zip"
if command -v zip >/dev/null && [ ! -f "$ZIP" ]; then
  (cd "$SRC" && zip -qr "$ZIP" . -x '*__pycache__*' '*.pyc')
fi

echo "Kuruldu: $SLUG $APP_VERSION (yalnız 127.0.0.1:$PORT; dış port açılmaz)"
echo "Anahtar:  $SLUG token-set"
echo "İstemci:  $SLUG client-add gcts.com.tr --domains gcts.com.tr"
echo "Kaldırma: bash $APP/uninstall.sh   (AGFO_KEEP_CONFIG=1 ile ayarlar kalır)"
