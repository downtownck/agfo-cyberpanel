#!/bin/bash
# AGFO DNS — Poweradmin (PowerDNS web arayuzu) + AGFO on panel.
# CyberPanel'in PowerDNS tablolarini (cyberpanel veritabani) dogrudan duzenler;
# Poweradmin'in kendi tablolari ayri "poweradmin" veritabaninda durur.
#
# Ortam degiskenleri (hepsi istege bagli):
#   AGFO_DNS_PORT=8827          dis port
#   AGFO_DNS_DOMAIN=alan.adi    sertifika/panel alan adi (verilmezse agfocert.net, agfo.app, hostname)
#   AGFO_DNS_ALLOW_IPS=1.2.3.4  panele erisebilecek IP'ler (virgulle)
#   AGFO_DNS_PHP=8.4            lsphp surumu (verilmezse 8.2+ en yenisi)
#   AGFO_DNS_NS1/NS2/HOSTMASTER yeni bolgeler icin varsayilanlar
set -euo pipefail
APP_VERSION="1.4.3"
SLUG="agfo-dns"
PA_VER="4.4.3"
PA_SHA="7ac0bf019dc183ba1790ec9dafa54bce124e251dda1a5e96f24fc965896262a9"
PA_URL="https://github.com/poweradmin/poweradmin/archive/refs/tags/v${PA_VER}.tar.gz"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR=/opt/agfo-dns
CFG="$DIR/config"
PORT="${AGFO_DNS_PORT:-8827}"
BACKEND=18097
PDNS_DB="cyberpanel"
PA_DB="poweradmin"
PA_USER="agfo_dns"
TS="$(date +%Y%m%d-%H%M%S)"
say() { echo "[$SLUG] $*"; }
die() { echo "[$SLUG] HATA: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "root gerekli"
[ -d /usr/local/CyberCP ] || die "CyberPanel yok"
command -v mysql >/dev/null || die "mysql istemcisi yok"
# Runner HOME'u /root olmadan calistirabilir: once /root/.my.cnf, sonra CyberPanel'in root sifresi.
export HOME=/root
if ! mysql -Ne "select 1" >/dev/null 2>&1 && [ -r /etc/cyberpanel/mysqlPassword ]; then
  MYCNF="$(mktemp)"; chmod 600 "$MYCNF"; trap 'rm -f "$MYCNF"' EXIT
  printf '[client]\nuser=root\npassword="%s"\n' "$(head -n1 /etc/cyberpanel/mysqlPassword | tr -d '\r\n')" > "$MYCNF"
  mysql() { command mysql --defaults-extra-file="$MYCNF" "$@"; }
fi
mysql -Ne "select 1" >/dev/null 2>&1 || die "root mysql erisimi yok (/root/.my.cnf ya da /etc/cyberpanel/mysqlPassword)"
mysql -Ne "select count(*) from ${PDNS_DB}.records" >/dev/null 2>&1 || die "${PDNS_DB}.records yok (PowerDNS/CyberPanel DNS kurulu mu?)"
umask 022
say "$APP_VERSION kurulumu basliyor (Poweradmin $PA_VER)"

# --- PHP ---
PHPBIN=""
for v in ${AGFO_DNS_PHP:-} 8.5 8.4 8.3 8.2; do
  [ -z "$v" ] && continue
  p="/usr/local/lsws/lsphp${v/./}/bin/php"
  [ -x "$p" ] || continue
  if "$p" -m 2>/dev/null | grep -qix intl && "$p" -m | grep -qix pdo_mysql && "$p" -m | grep -qix gettext; then PHPBIN="$p"; break; fi
done
[ -n "$PHPBIN" ] || die "intl + pdo_mysql + gettext iceren lsphp 8.2+ bulunamadi"
say "PHP: $PHPBIN"

# --- kullanici ve dizinler ---
id agfo-dns >/dev/null 2>&1 || useradd --system --home-dir "$DIR" --shell /usr/sbin/nologin agfo-dns
mkdir -p "$DIR/app" "$CFG" /var/lib/agfo/installed "/var/lib/agfo/packages/$SLUG"
cp -a "$HERE/app/." "$DIR/app/"
cp -a "$HERE/VERSION" "$HERE/uninstall.sh" "$HERE/README.md" "$DIR/" 2>/dev/null || true
chown -R root:root "$DIR/app"; chmod 755 "$DIR" "$DIR/app"; chmod 700 "$CFG"
chmod 755 "$DIR/app/agfo-dc-ssh"
ln -sfn "$DIR/app/agfo-dc-ssh" /usr/local/sbin/agfo-dc-ssh
command -v ssh >/dev/null && command -v ssh-keygen >/dev/null && "$DIR/app/agfo-dc-ssh" pubkey >/dev/null || say "UYARI: ssh istemcisi yok; ek SSH sunuculari calismaz"

# --- Poweradmin ---
CUR="$(cat "$DIR/poweradmin/.agfo-pa-version" 2>/dev/null || true)"
if [ "$CUR" != "$PA_VER" ]; then
  TMP="$(mktemp -d)"
  say "Poweradmin $PA_VER indiriliyor"
  curl -fsSL -o "$TMP/pa.tgz" "$PA_URL" || die "indirme basarisiz: $PA_URL"
  echo "$PA_SHA  $TMP/pa.tgz" | sha256sum -c --quiet - || die "Poweradmin sha256 tutmuyor"
  tar xzf "$TMP/pa.tgz" -C "$TMP"
  SRC="$TMP/poweradmin-$PA_VER"
  [ -f "$SRC/index.php" ] && [ -d "$SRC/vendor" ] || die "Poweradmin paketi beklenen yapida degil"
  if [ -f "$DIR/poweradmin/config/settings.php" ]; then cp -a "$DIR/poweradmin/config/settings.php" "$TMP/settings.php"; fi
  rm -rf "${DIR:?}/poweradmin.new"; mv "$SRC" "$DIR/poweradmin.new"
  rm -rf "$DIR/poweradmin.new/install" "$DIR/poweradmin.new/Dockerfile" "$DIR/poweradmin.new/docker-entrypoint.sh"
  [ -f "$TMP/settings.php" ] && cp -a "$TMP/settings.php" "$DIR/poweradmin.new/config/settings.php"
  echo "$PA_VER" > "$DIR/poweradmin.new/.agfo-pa-version"
  if [ -d "$DIR/poweradmin" ]; then mv "$DIR/poweradmin" "$DIR/poweradmin.old-$TS"; fi
  mv "$DIR/poweradmin.new" "$DIR/poweradmin"
  rm -rf "${TMP:?}"
  chown -R root:root "$DIR/poweradmin"
  find "$DIR/poweradmin" -type d -exec chmod 755 {} +
  find "$DIR/poweradmin" -type f -exec chmod 644 {} +
fi
# Mevcut agac (Domain Center, agfo-dc-update ile gelir) sahiplik ve izinleriyle oldugu gibi kalir.

# --- veritabani ---
if [ -f "$CFG/db.json" ]; then
  DBPW="$(python3 -c "import json;print(json.load(open('$CFG/db.json'))['password'])")"
else
  DBPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(24).replace('-','x').replace('_','y'))")"
  python3 -c "import json,sys;json.dump({'user':'$PA_USER','password':sys.argv[1]},open('$CFG/db.json','w'))" "$DBPW"
  chmod 600 "$CFG/db.json"
fi
mysql <<SQL
CREATE DATABASE IF NOT EXISTS \`${PA_DB}\` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
CREATE USER IF NOT EXISTS '${PA_USER}'@'localhost' IDENTIFIED BY '${DBPW}';
ALTER USER '${PA_USER}'@'localhost' IDENTIFIED BY '${DBPW}';
GRANT ALL PRIVILEGES ON \`${PA_DB}\`.* TO '${PA_USER}'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${PDNS_DB}\`.domains TO '${PA_USER}'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${PDNS_DB}\`.records TO '${PA_USER}'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${PDNS_DB}\`.domainmetadata TO '${PA_USER}'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${PDNS_DB}\`.cryptokeys TO '${PA_USER}'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${PDNS_DB}\`.comments TO '${PA_USER}'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${PDNS_DB}\`.supermasters TO '${PA_USER}'@'localhost';
GRANT SELECT, INSERT, UPDATE, DELETE ON \`${PDNS_DB}\`.tsigkeys TO '${PA_USER}'@'localhost';
FLUSH PRIVILEGES;
SQL
if ! mysql -Ne "select 1 from ${PA_DB}.users limit 1" >/dev/null 2>&1; then
  say "Poweradmin tablolari olusturuluyor"
  mysql "$PA_DB" < "$DIR/poweradmin/sql/poweradmin-mysql-db-structure.sql"
fi

# --- yonetici kullanicisi ve panel sifresi (yalnizca ilk kurulumda) ---
NEWCRED=""
APW=""
if [ "$(mysql -Ne "select count(*) from ${PA_DB}.users")" = "0" ]; then
  APW="$(python3 -c "import secrets;print(secrets.token_urlsafe(14))")"
  HASH="$("$PHPBIN" -r 'echo password_hash($argv[1], PASSWORD_BCRYPT);' "$APW")"
  mysql "$PA_DB" -e "INSERT INTO users (username,password,fullname,email,description,perm_templ,active,use_ldap) VALUES ('admin','${HASH}','AGFO','hostmaster@agfocert.net','',1,1,0);"
  NEWCRED="Poweradmin admin: $APW"
fi

# --- Poweradmin ayarlari ---
SESSKEY="$(python3 -c "import secrets;print(secrets.token_urlsafe(36))")"
if [ -f "$DIR/poweradmin/config/settings.php" ]; then
  SESSKEY="$(grep -oP "'session_key' => '\K[^']+" "$DIR/poweradmin/config/settings.php" || echo "$SESSKEY")"
fi
if [ -f "$DIR/poweradmin/config/settings.php" ]; then
  # Domain Center ayarlari (modules.agfo, tema, ns3/ns4 ...) elle yonetilir: dokunulmaz.
  cp -a "$DIR/poweradmin/config/settings.php" "$CFG/settings.php.bak-$TS"
  ls -1t "$CFG"/settings.php.bak-* 2>/dev/null | tail -n +6 | xargs -r rm -f
  say "settings.php korundu (yedek: $CFG/settings.php.bak-$TS)"
else
cat > "$DIR/poweradmin/config/settings.php" <<PHP
<?php
// AGFO DNS kurulumu tarafindan yazildi; yeniden kurulumda yenilenir.
return [
    'database' => [
        'host' => 'localhost',
        'user' => '${PA_USER}',
        'password' => '${DBPW}',
        'name' => '${PA_DB}',
        'type' => 'mysql',
        'charset' => 'utf8',
        'pdns_db_name' => '${PDNS_DB}',
    ],
    'security' => [
        'session_key' => '${SESSKEY}',
        'password_encryption' => 'bcrypt',
    ],
    'interface' => [
        'title' => 'AGFO DNS',
        'language' => 'tr_TR',
        'rows_per_page' => 50,
        'session_timeout' => 43200,
        'show_record_comments' => true,
    ],
    'dns' => [
        'backend' => 'sql',
        'hostmaster' => '${AGFO_DNS_HOSTMASTER:-hostmaster.agfocert.net}',
        'ns1' => '${AGFO_DNS_NS1:-ns1.agfocert.net}',
        'ns2' => '${AGFO_DNS_NS2:-ns2.agfocert.net}',
        'ttl' => 3600,
    ],
];
PHP
chown root:agfo-dns "$DIR/poweradmin/config/settings.php"; chmod 640 "$DIR/poweradmin/config/settings.php"
fi

# --- on panel ayarlari (varsa korunur) ---
CERT=""; KEY=""
for d in ${AGFO_DNS_DOMAIN:+/etc/letsencrypt/live/$AGFO_DNS_DOMAIN} /etc/letsencrypt/live/agfocert.net /etc/letsencrypt/live/agfo.app /etc/letsencrypt/live/$(hostname -f 2>/dev/null); do
  [ -f "$d/fullchain.pem" ] && { CERT="$d/fullchain.pem"; KEY="$d/privkey.pem"; break; }
done
[ -n "$CERT" ] || { CERT=/usr/local/lscp/conf/cert.pem; KEY=/usr/local/lscp/conf/key.pem; }
HOSTNAME_PUB="$(basename "$(dirname "$CERT")")"; [ "$HOSTNAME_PUB" = conf ] && HOSTNAME_PUB="$(hostname -f)"
PANELPW=""
if [ ! -f "$CFG/config.json" ]; then
  PANELPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(14))")"
fi
[ -z "$APW" ] && [ -f /root/agfo-dns-credentials.txt ] && APW="$(grep -oP 'Poweradmin admin: \K\S+' /root/agfo-dns-credentials.txt | tail -1 || true)"
PA_AUTOPW="$APW" python3 - "$CFG/config.json" "$PORT" "$CERT" "$KEY" "$HOSTNAME_PUB" "$PANELPW" "${AGFO_DNS_ALLOW_IPS:-}" <<'PY'
import json, os, sys, secrets
sys.path.insert(0, "/opt/agfo-dns/app")
path, port, cert, key, host, pw, allow = sys.argv[1:8]
os.environ["AGFO_DNS_CONFIG_DIR"] = os.path.dirname(path)
import server
cfg = {}
if os.path.exists(path):
    cfg = json.load(open(path))
cfg.setdefault("bind", "0.0.0.0")
cfg["port"] = int(port)
# keep a public address set later (own domain behind the web server); AGFO_DNS_PUBLIC_URL overrides
cfg["public_url"] = os.environ.get("AGFO_DNS_PUBLIC_URL") or cfg.get("public_url") or "https://%s:%s/" % (host, port)
cfg.setdefault("tls", {})
cfg["tls"].update({"enabled": True, "cert": cert, "key": key})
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
b.update({"host": "127.0.0.1", "port": 18097})
b.setdefault("key", secrets.token_urlsafe(24))
apw = os.environ.get("PA_AUTOPW") or ""
if apw:
    cfg["poweradmin"] = {"user": "admin", "password": apw}
json.dump(cfg, open(path, "w"), indent=2)
os.chmod(path, 0o600)
PY
rm -rf "$DIR/app/__pycache__"

if [ -n "$NEWCRED$PANELPW" ]; then
  { echo "AGFO DNS ($TS)"; [ -n "$PANELPW" ] && echo "Panel sifresi: $PANELPW"; [ -n "$NEWCRED" ] && echo "$NEWCRED"; } >> /root/agfo-dns-credentials.txt
  chmod 600 /root/agfo-dns-credentials.txt
fi

# --- servisler ---
sed "s#@PHP@#$PHPBIN#" "$HERE/systemd/agfo-dns-php.service" > /etc/systemd/system/agfo-dns-php.service
cp "$HERE/systemd/agfo-dns.service" "$HERE/systemd/agfo-dns-watch.service" "$HERE/systemd/agfo-dns-watch.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable agfo-dns-php agfo-dns >/dev/null 2>&1
systemctl restart agfo-dns-php; sleep 2; systemctl restart agfo-dns; sleep 2
systemctl is-active --quiet agfo-dns-php || die "agfo-dns-php calismiyor (journalctl -u agfo-dns-php)"
systemctl is-active --quiet agfo-dns || die "agfo-dns calismiyor (journalctl -u agfo-dns)"
systemctl enable --now agfo-dns-watch.timer >/dev/null 2>&1
be=$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$BACKEND/" || echo 000)
fe=$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:$PORT/healthz" || echo 000)
say "saglik: poweradmin $be, panel $fe"
[ "$fe" = 200 ] || die "panel yanit vermiyor"
case "$be" in 2*|3*) ;; *) die "Poweradmin yanit vermiyor ($be)";; esac

# --- port ---
VIA=""
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd -q --permanent --add-port="$PORT/tcp" && firewall-cmd -q --reload && VIA=firewalld
elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q active; then
  ufw allow "$PORT/tcp" >/dev/null && VIA=ufw
fi

# --- manifest ---
python3 - "$SLUG" "$APP_VERSION" "$PORT" "$VIA" <<'PY'
import json, sys, datetime
slug, ver, port, via = sys.argv[1:5]
json.dump({"slug": slug, "version": ver, "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "paths": ["/opt/agfo-dns"], "units": ["agfo-dns.service", "agfo-dns-php.service"],
           "ports": [{"port": int(port), "via": via}], "users": ["agfo-dns"],
           "databases": ["poweradmin"], "db_users": ["agfo_dns@localhost"],
           "files_added": ["/usr/local/sbin/agfo-dc-ssh", "/etc/systemd/system/agfo-dns.service", "/etc/systemd/system/agfo-dns-php.service", "/etc/systemd/system/agfo-dns-watch.service", "/etc/systemd/system/agfo-dns-watch.timer"],
           "upstream": {"poweradmin": "4.4.3"}},
          open("/var/lib/agfo/installed/%s.json" % slug, "w"), indent=1)
PY
[ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ] && cp -f "$AGFO_PKG_ZIP" "/var/lib/agfo/packages/$SLUG/" || true

URL="$(python3 -c "import json;c=json.load(open('$CFG/config.json'));print(c['public_url']+'?t='+c['auth']['login_token'])")"
echo "============================================================"
echo " AGFO DNS $APP_VERSION (Poweradmin $PA_VER)"
echo " Panel      : $(python3 -c "import json;print(json.load(open('$CFG/config.json'))['public_url'])")"
echo " Menu linki : (config.json -> public_url + ?t=login_token)"
[ -n "$NEWCRED$PANELPW" ] && echo " Sifreler   : /root/agfo-dns-credentials.txt"
[ -z "$VIA" ] && echo " UYARI: port $PORT sunucu icinde acilmadi; Hetzner ise Hetzner Console -> Firewall -> TCP $PORT ekleyin."
echo " Ek SSH     : agfo-dc-ssh add agspain agspain --label Ispanya"
echo " Kaldirma   : bash /opt/agfo-dns/uninstall.sh"
echo "============================================================"
