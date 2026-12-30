#!/usr/bin/env bash
# AGFO Kayitlar - butun AGFO sitelerinin kayitlari tek ekranda (yalniz Netcup).
# Adres: https://is.agfo.net.tr/kayitlar/  (yeni port acilmaz; servis yalniz 127.0.0.1'i dinler)
# Istege bagli: AGFO_REC_HOST=is.agfo.net.tr AGFO_REC_PORT= AGFO_REC_ADMIN=ckara@agfocert.com AGFO_REC_SYNC=1
set -euo pipefail
APP_VERSION="1.1.0"
SLUG="agfo-records"
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DIR=/opt/agfo-records
STATE=/var/lib/agfo-records
RMT=/opt/agfo-remote/config/config.json
EXTRA=/etc/agfo/dc-extra-links.json
MANIFEST="/var/lib/agfo/installed/$SLUG.json"
export PYTHONDONTWRITEBYTECODE=1
say() { echo "[$SLUG] $*"; }
die() { echo "[$SLUG] HATA: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "root gerekli"
for c in python3 curl runuser systemctl ss; do command -v "$c" >/dev/null || die "$c yok"; done
python3 -c 'import sys; sys.exit(sys.version_info < (3, 8))' || die "Python 3.8 gerekli"
[ "$(tr -d '[:space:]' < "$HERE/VERSION")" = "$APP_VERSION" ] || die "VERSION ile APP_VERSION uyusmuyor"
[ -f "$RMT" ] || die "AGFO Remote bulunamadi; bu paket Netcup icindir"
read -r RHOST RPORT < <(python3 -c "import json;t=json.load(open('$RMT')).get('tasks',{});print(t.get('host') or '-', int(t.get('port',18144))+1)")
HOST="${AGFO_REC_HOST:-$RHOST}"
# Ic port: once verilen, sonra onceki kurulumdaki, yoksa ilk bos port (18150-18199).
busy() { ss -ltnH "( sport = :$1 )" | grep -q .; }
PORT="${AGFO_REC_PORT:-}"
OLDPORT="$(python3 -c "import json;print(json.load(open('$STATE/config.json'))['port'])" 2>/dev/null || true)"
if [ -z "$PORT" ] && [ -n "$OLDPORT" ] && { systemctl is-active -q "$SLUG" || ! busy "$OLDPORT"; }; then PORT="$OLDPORT"; fi
if [ -z "$PORT" ]; then for p in $(seq 18150 18199); do busy "$p" || { PORT="$p"; break; }; done; fi
[ -n "$PORT" ] || die "18150-18199 arasinda bos port yok"
ADMIN="${AGFO_REC_ADMIN:-ckara@agfocert.com}"
[[ "$HOST" =~ ^[a-z0-9][a-z0-9.-]+$ && "$PORT" =~ ^[0-9]{4,5}$ && "$ADMIN" =~ ^[A-Za-z0-9._+-]+@[A-Za-z0-9.-]+$ ]] || die "ayar gecersiz"
VH="/usr/local/lsws/conf/vhosts/$HOST/vhost.conf"
[ -f "$VH" ] || die "$HOST yayin ayari bulunamadi"
PANO="http://127.0.0.1:$RPORT"
curl -fsS -m 10 -o /dev/null "$PANO/api/v1/info" || die "Pano yanit vermiyor ($PANO)"
if busy "$PORT" && ! { [ "$PORT" = "$OLDPORT" ] && systemctl is-active -q "$SLUG"; }; then die "port $PORT dolu"; fi
probe() { curl -s -m 15 -o /dev/null -w '%{http_code}' --resolve "$HOST:443:127.0.0.1" "https://$HOST$1" || true; }
BEFORE="$(probe /pano/)"
say "$APP_VERSION kurulumu basliyor (ic port $PORT)"

id "$SLUG" >/dev/null 2>&1 || useradd --system --home-dir "$STATE" --no-create-home --shell /usr/sbin/nologin "$SLUG"
install -d -m 0755 "$DIR" "$DIR/app" "$DIR/app/static"
install -m 0644 "$HERE"/app/*.py "$DIR/app/"
install -m 0644 "$HERE"/app/static/* "$DIR/app/static/"
install -m 0644 "$HERE/VERSION" "$HERE/README.md" "$HERE/CHANGELOG.md" "$DIR/"
install -m 0755 "$HERE/uninstall.sh" "$DIR/uninstall.sh"
install -d -m 0750 -o root -g "$SLUG" "$STATE" "$STATE/keys"
install -d -m 0700 -o "$SLUG" -g "$SLUG" "$STATE/data"
python3 - "$STATE/config.json" "$PORT" "$PANO" "$ADMIN" <<'PY'
import json, os, secrets, sys
p, port, pano, admin = sys.argv[1:]
try:
    c = json.load(open(p))
except (OSError, ValueError):
    c = {}
c.setdefault("admin_email", admin)
for k in ("menu_key", "panel_key"):
    if len(str(c.get(k, ""))) < 40:
        c[k] = secrets.token_urlsafe(36)
c.update(port=int(port), pano_api=pano)
fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
with os.fdopen(fd, "w") as f:
    json.dump(c, f, indent=1)
os.replace(p + ".tmp", p)
PY
chown "root:$SLUG" "$STATE/config.json"; chmod 0640 "$STATE/config.json"

cat > /usr/local/bin/agfo-kayitlar <<'W'
#!/bin/sh
# agfo-kayitlar          siteleri yeniden tara ve bagla
# agfo-kayitlar list     bagli siteler
exec env PYTHONDONTWRITEBYTECODE=1 /usr/bin/python3 /opt/agfo-records/app/sync.py "$@"
W
chmod 0750 /usr/local/bin/agfo-kayitlar
install -m 0644 "$HERE"/systemd/agfo-records.service "$HERE"/systemd/agfo-records-sync.service "$HERE"/systemd/agfo-records-sync.timer /etc/systemd/system/
systemctl daemon-reload
systemctl enable -q "$SLUG.service"
systemctl restart "$SLUG.service"
OK=0
for _ in $(seq 20); do curl -fsS -m 3 -o /dev/null "http://127.0.0.1:$PORT/kayitlar/saglik" 2>/dev/null && { OK=1; break; }; sleep 1; done
[ "$OK" = 1 ] || { journalctl -u "$SLUG" -n 20 --no-pager; die "servis yanit vermiyor"; }

# --- yayin: https://HOST/kayitlar/ (yalniz isaretli blok)
restart_web() { /usr/local/lsws/bin/lswsctrl restart >/dev/null 2>&1 || systemctl restart lsws; sleep 4; }
if [ -n "$(python3 "$DIR/app/patch.py" vhost add "$VH" "$PORT")" ]; then restart_web; fi
CODE="$(probe /kayitlar/saglik)"; AFTER="$(probe /pano/)"
if [ "$CODE" != 200 ] || [ "$AFTER" != "$BEFORE" ]; then
  python3 "$DIR/app/patch.py" vhost del "$VH" >/dev/null; restart_web
  die "yayin acilamadi (kayitlar: $CODE, pano: $BEFORE -> $AFTER). Yayin ayari geri alindi."
fi

# --- Domain Center menusu
MENU=0
if [ -x /usr/local/sbin/agfo-dc-tools-sync ]; then
  python3 "$DIR/app/patch.py" menu add "$EXTRA" "https://$HOST/kayitlar/" "$STATE/config.json"
  if /usr/local/sbin/agfo-dc-tools-sync >/dev/null 2>&1; then MENU=1; else say "UYARI: Domain Center menusu yenilenemedi"; fi
fi

# --- AGFO Panel ekrani (panelin kendi sayfasi)
PROOT="/home/${AGFO_PANEL_SITE:-panel.agfo.tr}/public_html"
PANEL=0
if [ -f "$PROOT/artisan" ] && [ -d "$PROOT/app/Filament/Pages" ]; then
  if bash "$HERE/panel/panel.sh" add "$PROOT" "$STATE/config.json" "$HERE/panel"; then PANEL=1; else say "UYARI: AGFO Panel ekrani eklenemedi"; fi
else say "AGFO Panel bulunamadi, ekran eklenmedi"; fi
install -m 0755 "$HERE/panel/panel.sh" "$DIR/panel.sh"

# --- siteler
if [ "${AGFO_REC_SYNC:-1}" = 1 ]; then
  say "siteler baglaniyor"
  python3 "$DIR/app/sync.py" || say "UYARI: bazi siteler baglanamadi (yeniden: agfo-kayitlar)"
fi
systemctl enable -q --now agfo-records-sync.timer

install -d -m 0755 /var/lib/agfo/installed
install -d -m 0700 "/var/lib/agfo/packages/$SLUG"
if [ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ]; then cp -f "$AGFO_PKG_ZIP" "/var/lib/agfo/packages/$SLUG/"
else ( cd "$HERE" && python3 -c "import shutil,sys;shutil.make_archive(sys.argv[1],'zip','.')" "/var/lib/agfo/packages/$SLUG/$SLUG-$APP_VERSION" ) || true; fi
python3 - "$MANIFEST" "$APP_VERSION" "$PORT" "$VH" "$EXTRA" "$MENU" "$PANEL" "$PROOT" <<'PY'
import json, sys, time
p, ver, port, vh, extra, menu, panel, proot = sys.argv[1:]
json.dump({"slug": "agfo-records", "version": ver, "installed_at": time.strftime("%Y-%m-%d %H:%M:%S"), "server": "netcup",
           "paths": ["/opt/agfo-records", "/var/lib/agfo-records"], "units": ["agfo-records.service", "agfo-records-sync.timer", "agfo-records-sync.service"],
           "ports": [{"port": int(port), "via": "loopback"}],
           "files_added": ["/usr/local/bin/agfo-kayitlar"] + ["/etc/systemd/system/" + u for u in ("agfo-records.service", "agfo-records-sync.timer", "agfo-records-sync.service")]
           + [proot + "/" + f for f in ("app/Filament/Pages/Kayitlar.php", "app/Http/Controllers/KayitlarController.php", "app/Console/Commands/KayitlarBaglan.php", "resources/views/filament/pages/kayitlar.blade.php",
                                        "public/css/agfo/kayitlar.css", "public/js/agfo/kayitlar.js", "public/js/agfo/kayitlar-ekran.js") if panel == "1"],
           "files_patched": [{"path": vh, "marker": "agfo-records"}],
           "entries_added": [{"path": extra, "key": "agfo_slug", "value": "agfo-records"}] if menu == "1" else [],
           "packages": [], "cron": [], "users": ["agfo-records"], "shared": []}, open(p, "w"), indent=1)
PY
chmod 0600 "$MANIFEST"
echo "============================================================"
echo " AGFO Kayitlar $APP_VERSION kuruldu"
echo " Adres    : https://$HOST/kayitlar/"
[ "$PANEL" = 1 ] && echo " Panel    : https://${AGFO_PANEL_SITE:-panel.agfo.tr}/admin/kayitlar"
echo " Giris    : Domain Center menusu > Kayitlar (sifresiz), ekip icin Pano hesabi"
echo " Yonetici : $(python3 -c "import json;print(json.load(open('$STATE/config.json'))['admin_email'])")"
echo " Siteler  : agfo-kayitlar list"
echo " Kaldirma : bash /opt/agfo-records/uninstall.sh"
echo "============================================================"
