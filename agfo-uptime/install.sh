#!/bin/bash
# AGFO Uptime - Uptime Kuma, sunucularin disindan izleme (agspain). Docker yok, Node.js ile.
# 127.0.0.1:3001'de dinler; ekran yalnizca Tailscale icinden: https://<makine>.<tailnet>.ts.net:8443
# Ortam degiskenleri (istege bagli): AGFO_UPTIME_PORT=3001 AGFO_UPTIME_HTTPS_PORT=8443
# Izlenecekler: /opt/agfo-uptime/config/targets.json (varsa, yalniz bos kurulumda yuklenir)
set -euo pipefail
export HOME=/root DEBIAN_FRONTEND=noninteractive
APP_VERSION="1.0.0"
SLUG="agfo-uptime"
KUMA_VER="2.5.13"
SRC_SHA="9968240ba82b8d2de27debf1f8031d3f75106db53df4f283997a6425c4140d1e"
DIST_SHA="1b31b32c0973ddab317f1cad577bc4a24f5de836b325c1679cfdedb84ef1bc55"
NODE_BASE="https://nodejs.org/dist/latest-v22.x"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR=/opt/agfo-uptime
DATA=/var/lib/agfo-uptime
W=/opt/agfo-uptime/work
PORT="${AGFO_UPTIME_PORT:-3001}"
HTTPS_PORT="${AGFO_UPTIME_HTTPS_PORT:-8443}"
say() { echo "[$SLUG] $*"; }
die() { echo "[$SLUG] HATA: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "root gerekli"
[ "$(uname -m)" = x86_64 ] || die "yalniz x86_64"
[[ "$PORT" =~ ^[0-9]+$ && "$HTTPS_PORT" =~ ^[0-9]+$ && "$HTTPS_PORT" != 443 ]] || die "port gecersiz"
for c in tailscale curl tar xz python3; do command -v "$c" >/dev/null || die "$c yok"; done
TSNAME="$(tailscale status --json | python3 -c 'import json,sys;print(json.load(sys.stdin)["Self"]["DNSName"].rstrip("."))')"
[ -n "$TSNAME" ] || die "Tailscale adi yok"
if [ ! -f /etc/systemd/system/agfo-uptime.service ] && ss -ltnH | awk '{print $4}' | grep -qE ":($PORT|$HTTPS_PORT)$"; then
  die "port dolu: $PORT/$HTTPS_PORT"
fi
FREE="$(df -Pm /opt | awk 'NR==2{print $4}')"
[ "$FREE" -ge 900 ] || die "bos disk yetersiz: ${FREE} MB (en az 900 MB)"
say "$APP_VERSION kurulumu basliyor (Uptime Kuma $KUMA_VER, bos disk ${FREE} MB)"

id "$SLUG" >/dev/null 2>&1 || useradd --system --home-dir "$DATA" --shell /usr/sbin/nologin "$SLUG"
mkdir -p "$DIR/config" "$DATA" /var/lib/agfo/installed /var/lib/agfo/packages/agfo-uptime
rm -rf /opt/agfo-uptime/work
mkdir -p "$W/node" "$W/kuma"
trap 'rm -rf /opt/agfo-uptime/work' EXIT

# Node.js: sistemden ayri, yalniz bu arac icin
say "Node.js indiriliyor"
curl -fsSL "$NODE_BASE/SHASUMS256.txt" -o "$W/sums"
NODE_LINE="$(grep -E '  node-v22[0-9.]+-linux-x64\.tar\.xz$' "$W/sums" | head -n1)"
[ -n "$NODE_LINE" ] || die "Node.js surumu bulunamadi"
curl -fsSL "$NODE_BASE/${NODE_LINE##* }" -o "$W/node.tar.xz"
echo "${NODE_LINE%% *}  $W/node.tar.xz" | sha256sum -c --quiet || die "Node.js ozeti tutmadi"
tar xJf "$W/node.tar.xz" -C "$W/node" --strip-components 1

say "Uptime Kuma indiriliyor"
G=https://github.com/louislam/uptime-kuma
curl -fsSL "$G/archive/refs/tags/$KUMA_VER.tar.gz" -o "$W/src.tgz"
curl -fsSL "$G/releases/download/$KUMA_VER/dist.tar.gz" -o "$W/dist.tgz"
echo "$SRC_SHA  $W/src.tgz" | sha256sum -c --quiet || die "kaynak ozeti tutmadi"
echo "$DIST_SHA  $W/dist.tgz" | sha256sum -c --quiet || die "dist ozeti tutmadi"
tar xzf "$W/src.tgz" -C "$W/kuma" --strip-components 1
tar xzf "$W/dist.tgz" -C "$W/kuma"

say "bagimliliklar kuruluyor (birkac dakika)"
( cd "$W/kuma" && PATH="$W/node/bin:$PATH" npm_config_cache="$W/npm" NODE_OPTIONS=--max-old-space-size=512 \
    nice npm ci --omit=dev --no-audit --no-fund --loglevel=error )

systemctl stop "$SLUG" 2>/dev/null || true
if [ -f "$DATA/kuma.db" ]; then cp -a "$DATA/kuma.db" "$DATA/kuma.db.onceki"; fi
rm -rf /opt/agfo-uptime/kuma /opt/agfo-uptime/node /opt/agfo-uptime/app
mkdir -p "$DIR/node/bin" "$DIR/app"
mv "$W/kuma" "$DIR/kuma"
mv "$W/node/bin/node" "$DIR/node/bin/node"
mv "$W/node/LICENSE" "$DIR/node/LICENSE"
rm -rf /opt/agfo-uptime/work
cp "$HERE/app/seed.py" "$DIR/app/"
cp "$HERE/VERSION" "$HERE/uninstall.sh" "$HERE/README.md" "$DIR/"
chown -R root:root "$DIR"
chmod -R a+rX "$DIR"
[ -f "$DATA/db-config.json" ] || echo '{"type":"sqlite"}' > "$DATA/db-config.json"
chown -R "$SLUG:$SLUG" "$DATA"
chmod 750 "$DATA"

sed "s/@PORT@/$PORT/" "$HERE/systemd/agfo-uptime.service" > /etc/systemd/system/agfo-uptime.service
systemctl daemon-reload
systemctl enable "$SLUG" >/dev/null 2>&1
start() {
  systemctl restart "$SLUG"
  for _ in $(seq 90); do
    curl -fsS -o /dev/null "http://127.0.0.1:$PORT/" 2>/dev/null && return 0
    sleep 2
  done
  die "yanit yok (journalctl -u $SLUG -n 50)"
}
start
if [ -f "$DIR/config/targets.json" ]; then
  systemctl stop "$SLUG"
  runuser -u "$SLUG" -- python3 "$DIR/app/seed.py" "$DATA/kuma.db" "$DIR/config/targets.json" \
    || { systemctl start "$SLUG"; die "liste yuklenemedi"; }
  start
fi

# Yalniz Tailscale ici (serve). 443'teki mevcut funnel ayarina dokunulmaz.
tailscale serve --bg --https="$HTTPS_PORT" "http://127.0.0.1:$PORT" >/dev/null

python3 - "$SLUG" "$APP_VERSION" "$PORT" "$HTTPS_PORT" <<'PY'
import json, sys, datetime
slug, ver, port, https = sys.argv[1:5]
json.dump({"slug": slug, "version": ver, "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "server": "agspain", "paths": ["/opt/" + slug, "/var/lib/" + slug], "units": [slug + ".service"],
           "ports": [{"port": int(port), "via": "loopback"}, {"port": int(https), "via": "tailscale-serve"}],
           "files_added": ["/etc/systemd/system/%s.service" % slug], "files_patched": [], "packages": [],
           "users": [slug]}, open("/var/lib/agfo/installed/%s.json" % slug, "w"), indent=1)
PY
if [ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ]; then cp -f "$AGFO_PKG_ZIP" /var/lib/agfo/packages/agfo-uptime/; fi

echo "============================================================"
echo " AGFO Uptime $APP_VERSION (Uptime Kuma $KUMA_VER)"
echo " Ekran    : https://$TSNAME:$HTTPS_PORT  (yalniz Tailscale)"
echo " Ilk acilista kullanici adi ve sifre orada belirlenir."
echo " Kaldirma : bash /opt/agfo-uptime/uninstall.sh"
echo "============================================================"
