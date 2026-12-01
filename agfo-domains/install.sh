#!/bin/bash
# AGFO Domains — DomainMOD (alan adi portfoyu: kayit firmasi, bitis tarihi, SSL) + AGFO on panel.
#   AGFO_DOM_PORT=8830          dis port
#   AGFO_DOM_ALLOW_IPS=1.2.3.4  panele erisebilecek IP'ler (virgulle)
#   AGFO_DOM_DOMAIN=alan.adi    sertifika/panel alan adi (verilmezse agfocert.net, agfo.app, hostname)
set -euo pipefail
APP_VERSION="1.0.1"
SLUG="agfo-domains"
DM_VER="4.27.0"
DM_SHA="dc2b99807206f836d3e0462f523183997b615025dcbeaf99902512194447cc5c"
DM_URL="https://github.com/domainmod/domainmod/archive/refs/tags/v${DM_VER}.tar.gz"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR=/opt/agfo-domains
CFG="$DIR/config"
PORT="${AGFO_DOM_PORT:-8830}"
BACKEND=18098
DB="domainmod"
DBUSER="agfo_domains"
TS="$(date +%Y%m%d-%H%M%S)"
say() { echo "[$SLUG] $*"; }
die() { echo "[$SLUG] HATA: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "root gerekli"
[ -d /usr/local/CyberCP ] || die "CyberPanel yok"
mysql -Ne "select 1" >/dev/null 2>&1 || die "root mysql erisimi yok (/root/.my.cnf)"
umask 022
say "$APP_VERSION kurulumu basliyor (DomainMOD $DM_VER)"

PHPBIN=""
for v in 8.4 8.3 8.5 8.2; do
  p="/usr/local/lsws/lsphp${v/./}/bin/php"
  [ -x "$p" ] || continue
  if "$p" -m | grep -qix pdo_mysql && "$p" -m | grep -qix mysqli && "$p" -m | grep -qix curl && "$p" -m | grep -qix gettext; then PHPBIN="$p"; break; fi
done
[ -n "$PHPBIN" ] || die "pdo_mysql + mysqli + curl + gettext iceren lsphp 8.2+ yok"
say "PHP: $PHPBIN"

id agfo-domains >/dev/null 2>&1 || useradd --system --home-dir "$DIR" --shell /usr/sbin/nologin agfo-domains
mkdir -p "$DIR/app" "$CFG" /var/lib/agfo/installed "/var/lib/agfo/packages/$SLUG"
cp -a "$HERE/app/." "$DIR/app/"
cp -a "$HERE/VERSION" "$HERE/uninstall.sh" "$HERE/README.md" "$DIR/" 2>/dev/null || true
chown -R root:root "$DIR/app"; chmod 755 "$DIR" "$DIR/app"; chmod 700 "$CFG"

CUR="$(cat "$DIR/domainmod/.agfo-dm-version" 2>/dev/null || true)"
if [ "$CUR" != "$DM_VER" ]; then
  TMP="$(mktemp -d)"
  say "DomainMOD $DM_VER indiriliyor"
  curl -fsSL -o "$TMP/dm.tgz" "$DM_URL" || die "indirme basarisiz"
  echo "$DM_SHA  $TMP/dm.tgz" | sha256sum -c --quiet - || die "DomainMOD sha256 tutmuyor"
  tar xzf "$TMP/dm.tgz" -C "$TMP"
  SRC="$TMP/domainmod-$DM_VER"
  [ -f "$SRC/index.php" ] && [ -d "$SRC/vendor" ] || die "DomainMOD paketi beklenen yapida degil"
  [ -f "$DIR/domainmod/_includes/config.inc.php" ] && cp -a "$DIR/domainmod/_includes/config.inc.php" "$SRC/_includes/config.inc.php"
  if [ -d "$DIR/domainmod/temp" ]; then rm -rf "$SRC/temp"; cp -a "$DIR/domainmod/temp" "$SRC/temp"; fi
  echo "$DM_VER" > "$SRC/.agfo-dm-version"
  rm -rf "${DIR:?}/domainmod.new"; mv "$SRC" "$DIR/domainmod.new"
  [ -d "$DIR/domainmod" ] && mv "$DIR/domainmod" "$DIR/domainmod.old-$TS"
  mv "$DIR/domainmod.new" "$DIR/domainmod"
  rm -rf "${TMP:?}"
fi
chown -R root:root "$DIR/domainmod"
find "$DIR/domainmod" -type d -exec chmod 755 {} +
find "$DIR/domainmod" -type f -exec chmod 644 {} +
mkdir -p "$DIR/domainmod/temp"; chown -R agfo-domains:agfo-domains "$DIR/domainmod/temp"; chmod 750 "$DIR/domainmod/temp"

if [ -f "$CFG/db.json" ]; then
  DBPW="$(python3 -c "import json;print(json.load(open('$CFG/db.json'))['password'])")"
else
  DBPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(24).replace('-','x').replace('_','y'))")"
  python3 -c "import json,sys;json.dump({'user':'$DBUSER','password':sys.argv[1]},open('$CFG/db.json','w'))" "$DBPW"
  chmod 600 "$CFG/db.json"
fi
mysql <<SQL
CREATE DATABASE IF NOT EXISTS \`${DB}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${DBUSER}'@'localhost' IDENTIFIED BY '${DBPW}';
ALTER USER '${DBUSER}'@'localhost' IDENTIFIED BY '${DBPW}';
GRANT ALL PRIVILEGES ON \`${DB}\`.* TO '${DBUSER}'@'localhost';
FLUSH PRIVILEGES;
SQL

SECRET="$(python3 -c "import secrets;print(secrets.token_hex(32))")"
if [ -f "$DIR/domainmod/_includes/config.inc.php" ]; then
  SECRET="$(grep -oP "secret_key\s*=\s*'\K[^']+" "$DIR/domainmod/_includes/config.inc.php" || echo "$SECRET")"
fi
sed -e "s|^\$web_root = .*|\$web_root = '';|" \
    -e "s|^\$dbname = .*|\$dbname = '${DB}';|" \
    -e "s|^\$dbusername = .*|\$dbusername = '${DBUSER}';|" \
    -e "s|^\$dbpassword = .*|\$dbpassword = '${DBPW}';|" \
    "$DIR/domainmod/_includes/config.SAMPLE.inc.php" > "$DIR/domainmod/_includes/config.inc.php"
if grep -qE '^\s*\$secret_key' "$DIR/domainmod/_includes/config.inc.php"; then
  sed -i "s|^\(\s*\)\$secret_key = .*|\1\$secret_key = '${SECRET}';|" "$DIR/domainmod/_includes/config.inc.php"
else
  printf "\n\$secret_key = '%s';\n" "$SECRET" >> "$DIR/domainmod/_includes/config.inc.php"
fi
chown root:agfo-domains "$DIR/domainmod/_includes/config.inc.php"; chmod 640 "$DIR/domainmod/_includes/config.inc.php"

CERT=""; KEY=""
for d in ${AGFO_DOM_DOMAIN:+/etc/letsencrypt/live/$AGFO_DOM_DOMAIN} /etc/letsencrypt/live/agfocert.net /etc/letsencrypt/live/agfo.app /etc/letsencrypt/live/$(hostname -f 2>/dev/null); do
  [ -f "$d/fullchain.pem" ] && { CERT="$d/fullchain.pem"; KEY="$d/privkey.pem"; break; }
done
[ -n "$CERT" ] || { CERT=/usr/local/lscp/conf/cert.pem; KEY=/usr/local/lscp/conf/key.pem; }
HOSTNAME_PUB="$(basename "$(dirname "$CERT")")"; [ "$HOSTNAME_PUB" = conf ] && HOSTNAME_PUB="$(hostname -f)"
PANELPW=""
[ -f "$CFG/config.json" ] || PANELPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(14))")"
python3 - "$CFG/config.json" "$PORT" "$CERT" "$KEY" "$HOSTNAME_PUB" "$PANELPW" "${AGFO_DOM_ALLOW_IPS:-}" <<'PY'
import json, os, sys, secrets
sys.path.insert(0, "/opt/agfo-domains/app")
path, port, cert, key, host, pw, allow = sys.argv[1:8]
os.environ["AGFO_DOM_CONFIG_DIR"] = os.path.dirname(path)
import server
cfg = json.load(open(path)) if os.path.exists(path) else {}
cfg.setdefault("bind", "0.0.0.0")
cfg["port"] = int(port)
cfg["public_url"] = "https://%s:%s/" % (host, port)
cfg.setdefault("tls", {}).update({"enabled": True, "cert": cert, "key": key})
a = cfg.setdefault("auth", {})
if pw:
    a["password_hash"] = server.hash_password(pw)
a.setdefault("login_token", secrets.token_urlsafe(32))
a.setdefault("token_login", True)
a.setdefault("session_ttl", 43200)
if allow:
    cfg["allow_ips"] = [x.strip() for x in allow.split(",") if x.strip()]
cfg.setdefault("allow_ips", [])
b = cfg.setdefault("backend", {})
b.update({"host": "127.0.0.1", "port": 18098})
b.setdefault("key", secrets.token_urlsafe(24))
json.dump(cfg, open(path, "w"), indent=2)
os.chmod(path, 0o600)
PY
rm -rf "$DIR/app/__pycache__"
if [ -n "$PANELPW" ]; then
  { echo "AGFO Domains ($TS)"; echo "Panel sifresi: $PANELPW"; } >> /root/agfo-domains-credentials.txt
  chmod 600 /root/agfo-domains-credentials.txt
fi

sed "s#@PHP@#$PHPBIN#" "$HERE/systemd/agfo-domains-php.service" > /etc/systemd/system/agfo-domains-php.service
cp "$HERE/systemd/agfo-domains.service" /etc/systemd/system/agfo-domains.service
cat > /etc/systemd/system/agfo-domains-cron.service <<'EOF'
[Unit]
Description=AGFO Domains - DomainMOD gunluk gorevler (bitis tarihi, guncellemeler)
[Service]
Type=oneshot
ExecStart=/usr/bin/curl -fsS -o /dev/null http://127.0.0.1:18098/cron.php
EOF
cat > /etc/systemd/system/agfo-domains-cron.timer <<'EOF'
[Unit]
Description=AGFO Domains - DomainMOD gunluk gorevler
[Timer]
OnCalendar=*-*-* 06:17:00
Persistent=true
[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable agfo-domains-php agfo-domains agfo-domains-cron.timer >/dev/null 2>&1
systemctl restart agfo-domains-php; sleep 2; systemctl restart agfo-domains; systemctl start agfo-domains-cron.timer; sleep 2
systemctl is-active --quiet agfo-domains-php || die "agfo-domains-php calismiyor"
systemctl is-active --quiet agfo-domains || die "agfo-domains calismiyor"
be=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$BACKEND/" || echo 000)
fe=$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:$PORT/healthz" || echo 000)
say "saglik: domainmod $be, panel $fe"
[ "$fe" = 200 ] || die "panel yanit vermiyor"

# --- ilk kurulum: DomainMOD sihirbazi + otomatik giris ---
if ! mysql -Ne "select 1 from ${DB}.users limit 1" >/dev/null 2>&1; then
  DMPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(14))")"
  echo "DomainMOD admin: $DMPW" >> /root/agfo-domains-credentials.txt; chmod 600 /root/agfo-domains-credentials.txt
  python3 "$DIR/app/dmwiz.py" "$DMPW" | grep -E "STEP|DONE|msg" || true
  mysql -Ne "select 1 from ${DB}.users limit 1" >/dev/null 2>&1 || die "DomainMOD sihirbazi tamamlanamadi; paneli acip elle tamamlayin"
fi
DMPW="$(grep -oP 'DomainMOD admin: \K\S+' /root/agfo-domains-credentials.txt 2>/dev/null | tail -1 || true)"
if [ -n "$DMPW" ]; then
  python3 - "$CFG/config.json" "$DMPW" <<'PY'
import json, sys
p, pw = sys.argv[1:3]
c = json.load(open(p))
c["autologin"] = {"path": "/", "cookie": "domainmod-gc-cookie", "user_field": "new_username",
                  "pass_field": "new_password", "user": "admin", "password": pw}
json.dump(c, open(p, "w"), indent=2)
PY
  systemctl restart agfo-domains
fi

VIA=""
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd -q --permanent --add-port="$PORT/tcp" && firewall-cmd -q --reload && VIA=firewalld
elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q active; then
  ufw allow "$PORT/tcp" >/dev/null && VIA=ufw
fi

python3 - "$SLUG" "$APP_VERSION" "$PORT" "$VIA" <<'PY'
import json, sys, datetime
slug, ver, port, via = sys.argv[1:5]
json.dump({"slug": slug, "version": ver, "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "paths": ["/opt/agfo-domains"],
           "units": ["agfo-domains.service", "agfo-domains-php.service", "agfo-domains-cron.service", "agfo-domains-cron.timer"],
           "ports": [{"port": int(port), "via": via}], "users": ["agfo-domains"],
           "databases": ["domainmod"], "db_users": ["agfo_domains@localhost"], "upstream": {"domainmod": "4.27.0"}},
          open("/var/lib/agfo/installed/%s.json" % slug, "w"), indent=1)
PY
[ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ] && cp -f "$AGFO_PKG_ZIP" "/var/lib/agfo/packages/$SLUG/" || true
echo "============================================================"
echo " AGFO Domains $APP_VERSION (DomainMOD $DM_VER)"
echo " Panel      : $(python3 -c "import json;print(json.load(open('$CFG/config.json'))['public_url'])")"
echo " Sifreler   : /root/agfo-domains-credentials.txt (menuden giriste sorulmaz)"
[ -z "$VIA" ] && echo " UYARI: port $PORT sunucu icinde acilmadi; Hetzner ise Hetzner Console -> Firewall -> TCP $PORT ekleyin."
echo " Kaldirma   : bash /opt/agfo-domains/uninstall.sh"
echo "============================================================"
