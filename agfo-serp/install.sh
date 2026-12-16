#!/bin/bash
# AGFO SERP - Google arama sonuclari bu sunucunun ulkesinden (agspain, Ispanya).
# Yalnizca Tailscale adresinde dinler (port 8890), X-AGFO-Key ister.
# Ortam degiskenleri (istege bagli): AGFO_SERP_PORT=8890
set -euo pipefail
APP_VERSION="1.0.0"
SLUG="agfo-serp"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR=/opt/agfo-serp
CFG="$DIR/config/config.json"
PORT="${AGFO_SERP_PORT:-8890}"
PW_VER="1.49.1"
say() { echo "[$SLUG] $*"; }
die() { echo "[$SLUG] HATA: $*" >&2; exit 1; }

[ "$(id -u)" = 0 ] || die "root gerekli"
command -v tailscale >/dev/null || die "tailscale yok"
TSIP="$(tailscale ip -4 2>/dev/null | head -n1)"
[ -n "$TSIP" ] || die "Tailscale adresi yok (tailscale up?)"
say "$APP_VERSION kurulumu basliyor (bind $TSIP:$PORT)"

export DEBIAN_FRONTEND=noninteractive
PRE_VENV=0; dpkg -s python3-venv >/dev/null 2>&1 && PRE_VENV=1
apt-get update -qq
apt-get install -y -qq python3-venv >/dev/null

id agfo-serp >/dev/null 2>&1 || useradd --system --home-dir /var/lib/agfo-serp --create-home --shell /usr/sbin/nologin agfo-serp
mkdir -p "$DIR/app" "$DIR/config" "$DIR/browsers" /var/lib/agfo/installed "/var/lib/agfo/packages/$SLUG" /var/lib/agfo-serp
cp -a "$HERE/app/." "$DIR/app/"
cp -a "$HERE/VERSION" "$HERE/uninstall.sh" "$HERE/README.md" "$DIR/" 2>/dev/null || true
chown -R agfo-serp:agfo-serp /var/lib/agfo-serp

# swap: 1 GB RAM'de Chromium icin 512 MB yedek (yalniz swap yoksa)
SWAP=""
if [ -z "$(swapon --show --noheadings 2>/dev/null)" ] && [ ! -f /swapfile.agfo-serp ]; then
  if fallocate -l 512M /swapfile.agfo-serp 2>/dev/null || dd if=/dev/zero of=/swapfile.agfo-serp bs=1M count=512 status=none; then
    chmod 600 /swapfile.agfo-serp; mkswap /swapfile.agfo-serp >/dev/null; swapon /swapfile.agfo-serp
    grep -q swapfile.agfo-serp /etc/fstab || echo '/swapfile.agfo-serp none swap sw 0 0 # agfo-serp' >> /etc/fstab
    say "512 MB swap eklendi"
  fi
fi
[ -f /swapfile.agfo-serp ] && SWAP=/swapfile.agfo-serp

# Playwright + Chromium
[ -x "$DIR/venv/bin/python" ] || python3 -m venv "$DIR/venv"
"$DIR/venv/bin/pip" install -q --upgrade pip >/dev/null
"$DIR/venv/bin/pip" install -q "playwright==$PW_VER"
export PLAYWRIGHT_BROWSERS_PATH="$DIR/browsers"
say "Chromium kuruluyor (birkac dakika surebilir)"
"$DIR/venv/bin/python" -m playwright install --with-deps --only-shell chromium >/dev/null 2>&1 \
  || "$DIR/venv/bin/python" -m playwright install --with-deps chromium >/dev/null
chmod -R a+rX "$DIR"

# ayarlar (anahtar korunur)
python3 - "$CFG" "$TSIP" "$PORT" <<'PY'
import json, os, secrets, sys
path, bind, port = sys.argv[1:4]
cfg = {}
if os.path.exists(path):
    try:
        cfg = json.load(open(path))
    except ValueError:
        cfg = {}
cfg["bind"] = bind
cfg["port"] = int(port)
cfg.setdefault("key", secrets.token_urlsafe(24))
json.dump(cfg, open(path, "w"), indent=1)
PY
chown root:agfo-serp "$CFG"; chmod 640 "$CFG"; chmod 750 "$DIR/config"; chown root:agfo-serp "$DIR/config"

cp "$HERE/systemd/agfo-serp.service" /etc/systemd/system/agfo-serp.service
systemctl daemon-reload
systemctl enable agfo-serp >/dev/null 2>&1
systemctl restart agfo-serp
sleep 3
systemctl is-active --quiet agfo-serp || die "servis calismiyor (journalctl -u agfo-serp -n 50)"
KEY="$(python3 -c "import json;print(json.load(open('$CFG'))['key'])")"
curl -fsS "http://$TSIP:$PORT/healthz" >/dev/null || die "servis yanit vermiyor"
say "deneme aramasi yapiliyor"
TEST="$(curl -s -m 90 -H "X-AGFO-Key: $KEY" "http://$TSIP:$PORT/search?q=certificado+brcgs&hl=es&gl=es&host=www.google.es" || true)"
say "deneme: $(echo "$TEST" | python3 -c "import json,sys
try:
  d=json.load(sys.stdin); print(d.get('status'), len(d.get('urls',[])), 'sonuc', (d.get('urls') or [''])[0])
except Exception: print('okunamadi')")"

python3 - "$SLUG" "$APP_VERSION" "$PORT" "$SWAP" "$PRE_VENV" <<'PY'
import json, sys, datetime
slug, ver, port, swap, pre = sys.argv[1:6]
json.dump({"slug": slug, "version": ver, "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
           "server": "agspain", "paths": ["/opt/agfo-serp", "/var/lib/agfo-serp"], "units": ["agfo-serp.service"],
           "ports": [{"port": int(port), "via": "tailscale-bind"}],
           "files_added": ["/etc/systemd/system/agfo-serp.service"] + ([swap] if swap else []),
           "files_patched": ([{"path": "/etc/fstab", "marker": "# agfo-serp"}] if swap else []),
           "packages": [{"name": "python3-venv", "preexisting": pre == "1"}], "users": ["agfo-serp"]},
          open("/var/lib/agfo/installed/%s.json" % slug, "w"), indent=1)
PY
[ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ] && cp -f "$AGFO_PKG_ZIP" "/var/lib/agfo/packages/$SLUG/" || true

echo "============================================================"
echo " AGFO SERP $APP_VERSION"
echo " Servis   : http://$TSIP:$PORT"
echo " Anahtar  : $KEY"
echo " CMX Plus : SEO -> Google - ES -> Ayarlar: Servis + Anahtar"
echo " Kaldirma : bash /opt/agfo-serp/uninstall.sh"
echo "============================================================"
