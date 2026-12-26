#!/bin/bash
# AGFO Remote — MeshCentral tabanli uzaktan yonetim (Windows PC'ler):
# ekran kontrolu, dosya transferi, uzak PowerShell/CMD, envanter.
# Hedef: Netcup (agfocert.net). Idempotent; ayarlar ve MeshCentral verisi korunur.
#
# Ortam degiskenleri (hepsi istege bagli):
#   AGFO_RMT_PORT=8831           dis port (web paneli + ajan baglantisi)
#   AGFO_RMT_GATE_PORT=8832      giris gecidi portu (menu linki: token -> tek kullanimlik jeton)
#   AGFO_RMT_GATE_USER=admin     gecidin oturum actigi MeshCentral kullanicisi
#   AGFO_RMT_EMBED_HOST=remote.agfo.net.tr  Domain Center icinde acilis icin alt alan adi
#                                (CyberPanel'de sitesi varsa kendiliginden kullanilir; "" kapatir)
#   AGFO_RMT_PANEL_HOST / AGFO_RMT_PANEL_ORIGIN  AGFO Panel icinde acilis: ikinci alt alan adi ve panelin adresi (https://...)
#                                (alt alan adi onceden acilir ve yalniz kisisel cihazlara sinirlanir: agfo-ts-gate on <ad>)
#   AGFO_RMT_HOST=agfocert.net   panel ve ajanlarin baglanacagi alan adi
#   AGFO_RMT_CERT / AGFO_RMT_KEY sertifika dosyalari (verilmezse LE / CyberPanel sertifikasi)
#   AGFO_RMT_ALLOW_IPS=1.2.3.4   panele giris yapabilecek IP'ler (virgulle; ajanlari etkilemez)
#   AGFO_RMT_NODE_MAJOR=24       Node.js LTS ana surumu (>=22.21 gerekli)
#   AGFO_RMT_MC_VERSION=1.3.2    MeshCentral surumu (verilmezse npm'deki en yeni)
#   AGFO_RMT_ADMIN_EMAIL=...     dogrulama kodunun gidecegi adres (varsayilan ckara@agfocert.com)
#   AGFO_RMT_SMTP_HOST/PORT/USER/PASS/FROM/TLS  kod e-postasi icin SMTP (varsayilan yerel Postfix 127.0.0.1:25)
#   AGFO_RMT_MATRIX=1            mesajlasma icin Matrix sunucusu (Continuwuity, resmi Debian deposundan; 0 kapatir)
#   AGFO_RMT_MX_PORT=18133       Matrix ic portu (yalnizca 127.0.0.1; disariya https://<embed>/_matrix)
#   AGFO_RMT_HUB_DIRECT_PORT=8833  programlarin dogrudan baglandigi TLS portu (web sunucusu yeniden baslasa da kopmaz)
#   AGFO_RMT_TASKS=1             is takibi icin Vikunja (Docker; 0 kapatir), AGFO_RMT_TASKS_HOST=is.agfo.net.tr, AGFO_RMT_TASKS_PORT=18144 (+1 Vikunja ic portu)
#   AGFO_RMT_MEET=1              gorusme/toplanti icin Jitsi Meet (Docker; 0 kapatir)
#   AGFO_RMT_MEET_HOST=meet.agfo.net.tr  Jitsi alt alan adi (CyberPanel alt alan adi + DNS + sertifika kurulumda acilir)
#   AGFO_RMT_MEET_PORT=18140     Jitsi web ic portu (yalnizca 127.0.0.1; +1 https, +2 jicofo, +3 jvb); medya UDP 10000
set -euo pipefail
APP_VERSION="2.24.1"
SLUG="agfo-remote"
HERE="$(cd "$(dirname "$0")" && pwd)"
DIR=/opt/agfo-remote
CFG="$DIR/config"
MC="$DIR/mc"
DATA="$MC/meshcentral-data"
PORT="${AGFO_RMT_PORT:-8831}"
GATE_PORT="${AGFO_RMT_GATE_PORT:-8832}"
GATE_DIR="$DIR/gate"
DC_EXTRA=/etc/agfo/dc-extra-links.json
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
if ss -ltn "( sport = :$GATE_PORT )" 2>/dev/null | grep -q LISTEN && ! systemctl is-active -q "$SLUG-gate"; then die "port $GATE_PORT dolu"; fi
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
install -d -m 0700 -o agfo-remote -g agfo-remote "$GATE_DIR"
cp -a "$HERE/app/." "$DIR/app/"
rm -rf "$DIR/client" && cp -a "$HERE/client" "$DIR/client" && chown -R root:root "$DIR/client" && chmod -R u=rwX,go=rX "$DIR/client"
# 1.8.x programlar once bu ara surume gecer (yeni arayuzu derleyebilen guncelleyici), sonra en guncel surume
rm -rf "$DIR/client-gecis"
if [ -d "$HERE/client-gecis" ]; then cp -a "$HERE/client-gecis" "$DIR/client-gecis" && chown -R root:root "$DIR/client-gecis" && chmod -R u=rwX,go=rX "$DIR/client-gecis"; fi
cp -a "$HERE/VERSION" "$HERE/uninstall.sh" "$HERE/README.md" "$DIR/"
chown -R root:root "$DIR/app"; find "$DIR/app" -type d -exec chmod 755 {} +; find "$DIR/app" -type f -exec chmod 0644 {} +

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
  # hub ve gecit MeshCentral'in node_modules'unu kullanir: yalnizca MeshCentral degisirken durur
  systemctl stop "$SLUG-gate" "$SLUG-hub" >/dev/null 2>&1 || true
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

# --- Domain Center icinde acilis (agfo.net.tr alt alan adi) ---
if [ -z "${AGFO_RMT_EMBED_HOST+x}" ] && [ -f /usr/local/lsws/conf/vhosts/remote.agfo.net.tr/vhost.conf ]; then
  export AGFO_RMT_EMBED_HOST=remote.agfo.net.tr
fi

# --- ayarlar ---
PUBLIC_URL="$(python3 "$DIR/app/mkconfig.py" "$CFG/config.json" "$DATA/config.json" "$HOST" "$PORT" "$CERT" "$KEY" "$GATE_DIR/gate.json" "$GATE_PORT")"
chown agfo-remote:agfo-remote "$DATA/config.json" "$GATE_DIR/gate.json"
ADMIN_EMAIL="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['admin_email'])")"
SEC_MODE="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['security']['mode'])")"
SETTINGS_URL="$(python3 -c "import json;c=json.load(open('$CFG/config.json'))['gate'];print(c['public_url']+'ayarlar?t='+c['token'])")"
EMBED_HOST="$(python3 -c "import json;print(json.load(open('$CFG/config.json')).get('embed_host',''))")"
GATE_USER="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['gate']['user'])")"
GATE_URL="$(python3 -c "import json;c=json.load(open('$CFG/config.json'))['gate'];print(c['public_url']+'?t='+c['token'])")"
install -m 0644 -o agfo-remote -g agfo-remote "$CERT" "$DATA/webserver-cert-public.crt"
install -m 0600 -o agfo-remote -g agfo-remote "$KEY" "$DATA/webserver-cert-private.key"

# --- ilk yonetici (yalnizca ilk kurulumda) ---
NEWPW=""
if [ ! -f "$CFG/admin-created" ]; then
  NEWPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(18))")"
  say "ilk yonetici hesabi olusturuluyor (ilk calistirmada MeshCentral modulleri iner, birkac dakika surebilir)"
  ( cd "$MC" && asuser timeout 900 \
      "$NODE" node_modules/meshcentral --createaccount admin --pass "$NEWPW" \
      --email "$ADMIN_EMAIL" --name "AGFO Admin" ) || die "yonetici hesabi olusturulamadi"
  ( cd "$MC" && asuser timeout 300 \
      "$NODE" node_modules/meshcentral --adminaccount admin ) || die "yonetici yetkisi verilemedi"
  date -Iseconds > "$CFG/admin-created"; chmod 600 "$CFG/admin-created"
  { echo "AGFO Remote ($TS)"; echo "Kullanici: admin"; echo "Sifre    : $NEWPW"; echo "Dogrulama yontemi: AGFO Remote Ayarlar ekranindan"; } >> "$CRED"
  chmod 600 "$CRED"
fi
# --- tema (AGFO Domain Center paleti) ---
install -d "$MC/meshcentral-web/public/styles"
install -m 0644 "$DIR/app/theme/custom.css" "$MC/meshcentral-web/public/styles/custom.css"
chown -R agfo-remote:agfo-remote "$MC"

# --- dogrulama yontemi (Ayarlar ekranindan; varsayilan kapali) — MeshCentral durmusken ---
( cd "$MC" && asuser "$NODE" "$DIR/app/setuser.js" "$MC" "$GATE_USER" "$ADMIN_EMAIL" "$SEC_MODE" ) || die "hesap dogrulama ayari yapilamadi"

# --- Matrix (Continuwuity) — mesajlasma; basarisiz olursa AGFO Remote mesajlari hub uzerinden calismaya devam eder ---
MX_OK=0; MX_PKG_PRE=1; MX_BIN=""; MX_VER=""
MX_PORT="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['matrix']['port'])")"
MX_SERVER="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['matrix'].get('server_name',''))")"
if [ "${AGFO_RMT_MATRIX:-1}" = 1 ] && [ -n "$MX_SERVER" ] && command -v apt-get >/dev/null; then
  CODE="$(. /etc/os-release 2>/dev/null; echo "${VERSION_CODENAME:-}")"
  case "$CODE" in bookworm|jammy|noble|trixie) ;; *) say "UYARI: Matrix: '$CODE' icin paket yok; atlandi"; CODE="" ;; esac
  if [ -n "$CODE" ]; then
    if dpkg -s continuwuity >/dev/null 2>&1; then
      [ -f "$CFG/matrix-pkg-ours" ] && MX_PKG_PRE=0
    else
      MX_PKG_PRE=0
      say "Matrix sunucusu (Continuwuity) kuruluyor"
      install -d -m 0755 /etc/apt/keyrings
      if curl -fsSL -o /etc/apt/keyrings/agfo-continuwuity.asc https://forgejo.ellis.link/api/packages/continuwuation/debian/repository.key; then
        echo "deb [signed-by=/etc/apt/keyrings/agfo-continuwuity.asc] https://forgejo.ellis.link/api/packages/continuwuation/debian $CODE stable" > /etc/apt/sources.list.d/agfo-continuwuity.list
        apt-get update -qq </dev/null >/dev/null 2>&1 || true
        if DEBIAN_FRONTEND=noninteractive apt-get install -y -qq -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold continuwuity </dev/null >"$CFG/matrix-install.log" 2>&1; then
          date -Iseconds > "$CFG/matrix-pkg-ours"
        else
          tail -5 "$CFG/matrix-install.log"; say "UYARI: Matrix paketi kurulamadi"
        fi
      else
        say "UYARI: Matrix deposu anahtari indirilemedi"
      fi
    fi
    # paketin kendi servisi kullanilmaz (ayar ve veri AGFO Remote'ta)
    for u in continuwuity conduwuit; do systemctl --no-pager list-unit-files "$u.service" </dev/null >/dev/null 2>&1 && systemctl disable --now "$u" </dev/null >/dev/null 2>&1; done
    for b in /usr/sbin/conduwuit /usr/bin/conduwuit /usr/sbin/continuwuity /usr/bin/continuwuity; do [ -x "$b" ] && { MX_BIN="$b"; break; }; done
    [ -n "$MX_BIN" ] || MX_BIN="$(command -v conduwuit || command -v continuwuity || true)"
    if [ -n "$MX_BIN" ]; then
      MX_VER="$(dpkg-query -W -f='${Version}' continuwuity 2>/dev/null || true)"
      install -d -m 0700 -o agfo-remote -g agfo-remote /var/lib/agfo-remote-matrix
      chown -R agfo-remote:agfo-remote "$DIR/matrix"; chmod 700 "$DIR/matrix"
      cat > /etc/systemd/system/agfo-remote-matrix.service <<UNIT
[Unit]
Description=AGFO Remote Matrix (Continuwuity) — mesajlasma
After=network-online.target
Wants=network-online.target

[Service]
User=agfo-remote
Group=agfo-remote
Environment=CONTINUWUITY_CONFIG=$DIR/matrix/continuwuity.toml
ExecStart=$MX_BIN
Restart=on-failure
RestartSec=5
NoNewPrivileges=true
ProtectSystem=full
ReadWritePaths=/var/lib/agfo-remote-matrix

[Install]
WantedBy=multi-user.target
UNIT
      systemctl daemon-reload
      systemctl enable agfo-remote-matrix >/dev/null 2>&1
      systemctl restart agfo-remote-matrix
      for _ in $(seq 1 40); do
        [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$MX_PORT/_matrix/client/versions" || true)" = 200 ] && { MX_OK=1; break; }
        sleep 1
      done
      [ "$MX_OK" = 1 ] || { journalctl -u agfo-remote-matrix -n 15 --no-pager; say "UYARI: Matrix yanit vermiyor"; }
      # ilk kullanici (sunucu yoneticisi): bu acilmadan ayardaki kayit anahtari calismaz
      if [ "$MX_OK" = 1 ]; then
        # anahtar servis acildiktan birkac saniye sonra yazilir ve her baslatmada yenilenir: bekleyerek dene
        MXA_OK=0
        for _ in $(seq 1 10); do
          if out="$(python3 "$DIR/app/mxadmin.py" "$MX_PORT" "$CFG/matrix-admin.json" 2>&1)"; then say "Matrix: $out"; MXA_OK=1; break; fi
          sleep 2
        done
        [ "$MXA_OK" = 1 ] || say "UYARI: Matrix yonetici hesabi acilamadi ($out); mesajlar hub uzerinden calisir"
      fi
    fi
  fi
fi
if [ "$MX_OK" != 1 ] && [ -f /etc/systemd/system/agfo-remote-matrix.service ]; then :; fi

# --- servisler ---
cp "$HERE/systemd/agfo-remote.service" "$HERE/systemd/agfo-remote-gate.service" "$HERE/systemd/agfo-remote-hub.service" "$HERE/systemd/agfo-remote-apply.path" "$HERE/systemd/agfo-remote-apply.service" "$HERE/systemd/agfo-remote-certwatch.service" "$HERE/systemd/agfo-remote-certwatch.timer" /etc/systemd/system/
systemctl daemon-reload
systemctl enable "$SLUG" "$SLUG-gate" "$SLUG-hub" >/dev/null 2>&1
systemctl restart "$SLUG"
systemctl enable --now agfo-remote-certwatch.timer agfo-remote-apply.path >/dev/null 2>&1
say "servis bekleniyor"
ok=0
for _ in $(seq 1 120); do
  code="$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:$PORT/health.ashx" || true)"
  [ "$code" = 200 ] && { ok=1; break; }
  systemctl is-active -q "$SLUG" || break
  sleep 3
done
[ "$ok" = 1 ] || { journalctl -u "$SLUG" -n 30 --no-pager; die "MeshCentral yanit vermiyor"; }
# hub ve gecit yalnizca degistiyse yeniden baslar: her kurulumda bagli programlar kopmasin
svc_sum() { cat "$@" 2>/dev/null | sha256sum | cut -c1-64 || true; }
NODE_BIN_SUM="$(cat "$DIR/node/.agfo-node-version" 2>/dev/null || true)"
HUB_SUM="$(svc_sum "$DIR/app/hub.js" "$GATE_DIR/gate.json" /etc/systemd/system/agfo-remote-hub.service; echo "$NODE_BIN_SUM")"
GATE_SUM="$(svc_sum "$DIR/app/gate.js" "$GATE_DIR/gate.json" /etc/systemd/system/agfo-remote-gate.service; echo "$NODE_BIN_SUM")"
HUB_PORT_NOW="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['hub_port'])")"
hub_sessions() { curl -s --max-time 3 "http://127.0.0.1:$HUB_PORT_NOW/hub/healthz" 2>/dev/null | awk '{print ($3==""?0:$3)}'; }
if ! systemctl is-active -q "$SLUG-hub"; then
  systemctl restart "$SLUG-hub"; echo "$HUB_SUM" > "$CFG/hub.sum"
elif [ "$HUB_SUM" != "$(cat "$CFG/hub.sum" 2>/dev/null)" ]; then
  if [ "$(hub_sessions)" = 0 ]; then
    systemctl restart "$SLUG-hub"; echo "$HUB_SUM" > "$CFG/hub.sum"; say "hub yeniden baslatildi"
  else
    # acik ekran/dosya oturumu var: kesmemek icin oturumlar bitince (en cok 6 saat) yeniden baslat
    systemctl stop agfo-remote-hub-later 2>/dev/null || true
    systemd-run --quiet --unit agfo-remote-hub-later --collect /bin/bash -c "for i in \$(seq 1 720); do n=\$(curl -s --max-time 3 http://127.0.0.1:$HUB_PORT_NOW/hub/healthz | awk '{print (\$3==\"\"?0:\$3)}'); [ \"\$n\" = 0 ] && break; sleep 30; done; systemctl restart $SLUG-hub; echo '$HUB_SUM' > '$CFG/hub.sum'" || { systemctl restart "$SLUG-hub"; echo "$HUB_SUM" > "$CFG/hub.sum"; }
    say "acik oturum var: hub, oturumlar bitince yeniden baslayacak"
  fi
fi
if [ "$GATE_SUM" != "$(cat "$CFG/gate.sum" 2>/dev/null)" ] || ! systemctl is-active -q "$SLUG-gate"; then systemctl restart "$SLUG-gate"; echo "$GATE_SUM" > "$CFG/gate.sum"; fi
sleep 2
HUB_PORT="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['hub_port'])")"
curl -s "http://127.0.0.1:$HUB_PORT/hub/healthz" | grep -q '^ok' || { journalctl -u "$SLUG-hub" -n 20 --no-pager; die "hub yanit vermiyor"; }
[ "$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:$GATE_PORT/healthz" || true)" = 200 ] || { journalctl -u "$SLUG-gate" -n 20 --no-pager; die "giris gecidi yanit vermiyor"; }

# --- OpenLiteSpeed vekili: https://$EMBED_HOST -> MeshCentral, /go ve /ayarlar -> gecit ---
EMBED_OK=0
export PANEL_HOST; PANEL_HOST="$(python3 -c "import json;print(json.load(open('$CFG/config.json')).get('panel_host',''))")"
for EH in "$EMBED_HOST" "$PANEL_HOST"; do
VH="/usr/local/lsws/conf/vhosts/$EH/vhost.conf"
if [ -n "$EH" ] && [ -f "$VH" ]; then
  EH_MX="$MX_OK"; [ "$EH" = "$EMBED_HOST" ] || EH_MX=0
  RELAY_PORT="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['relay_port'])")"
  VH_BEFORE="$(sha256sum "$VH" | cut -c1-64)"
  python3 - "$VH" "$PORT" "$GATE_PORT" "$RELAY_PORT" "$HUB_PORT" "$MX_PORT" "$EH_MX" "$([ "$EH" = "$EMBED_HOST" ] && echo 0 || echo 1)" <<'PY'
import os, re, sys
p, port, gport, rport, hport, mxport, mxok, ephost = sys.argv[1:9]
t = open(p).read()
t = re.sub(r"\n?# agfo-remote-embed:start.*?# agfo-remote-embed:end\n?", "\n", t, flags=re.S)
block = """
# agfo-remote-embed:start
extprocessor agforemote {
  type                    proxy
  address                 https://127.0.0.1:%s
  maxConns                200
  pcKeepAliveTimeout      600
  initTimeout             60
  retryTimeout            0
  respBuffer              0
}

extprocessor agforemotegate {
  type                    proxy
  address                 https://127.0.0.1:%s
  maxConns                50
  pcKeepAliveTimeout      60
  initTimeout             60
  retryTimeout            0
  respBuffer              0
}

%s
context /go {
  type                    proxy
  handler                 agforemotegate
  addDefaultCharset       off
}

context /ayarlar {
  type                    proxy
  handler                 agforemotegate
  addDefaultCharset       off
}

context /baglan {
  type                    proxy
  handler                 agforemotegate
  addDefaultCharset       off
}

context /k/ {
  type                    proxy
  handler                 agforemotegate
  addDefaultCharset       off
}

context / {
  type                    proxy
  handler                 agforemote
  addDefaultCharset       off
}

websocket /hub {
  address                 127.0.0.1:%s
}

websocket / {
  address                 127.0.0.1:%s
}
# agfo-remote-embed:end
"""
mxblock = ("""extprocessor agforemotematrix {
  type                    proxy
  address                 http://127.0.0.1:%s
  maxConns                100
  pcKeepAliveTimeout      120
  initTimeout             60
  retryTimeout            0
  respBuffer              0
}

context /_matrix {
  type                    proxy
  handler                 agforemotematrix
  addDefaultCharset       off
}

context /.well-known/matrix {
  type                    proxy
  handler                 agforemotematrix
  addDefaultCharset       off
}
""" % mxport) if mxok == "1" else ""
block = block % (port, gport, mxblock, hport, rport)
if ephost == "1":  # panel adresi: programlarin hub baglantisi burada yok, hepsi denetimli aktaricidan gecer
    block = re.sub(r"websocket /hub \{.*?\n\}\n\n", "", block, flags=re.S)
st = os.stat(p)
open(p + ".tmp", "w").write(t.rstrip("\n") + "\n" + block)
os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid)
os.replace(p + ".tmp", p)
PY
  # OLS yeniden baslatmasi vekilden gecen baglantilari (5 dk icinde) koparir: yalnizca ayar degistiyse
  if [ "$VH_BEFORE" != "$(sha256sum "$VH" | cut -c1-64)" ]; then
    /usr/local/lsws/bin/lswsctrl restart >/dev/null 2>&1 || systemctl restart lsws
    sleep 3
  fi
  code="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$EH:443:127.0.0.1" "https://$EH/health.ashx" || true)"
  [ "$code" = 200 ] && { [ "$EH" != "$EMBED_HOST" ] || EMBED_OK=1; } || say "UYARI: https://$EH yanit vermiyor ($code)"
  ss -ltn "( sport = :$RELAY_PORT )" | grep -q LISTEN || say "UYARI: websocket aktarici (127.0.0.1:$RELAY_PORT) dinlemiyor"
  if [ "$EH_MX" = 1 ]; then
    code="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$EH:443:127.0.0.1" "https://$EH/_matrix/client/versions" || true)"
    [ "$code" = 200 ] || say "UYARI: https://$EH/_matrix yanit vermiyor ($code)"
  fi
fi
done

# --- port ---
DIRECT_PORT="$(python3 -c "import json;print(json.load(open('$CFG/config.json')).get('hub_direct_port',8833))")"
VIA=""
if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
  for p in "$PORT" "$GATE_PORT" "$DIRECT_PORT"; do
    firewall-cmd -q --add-port="$p/tcp" || true
    firewall-cmd -q --permanent --add-port="$p/tcp" && VIA=firewalld
  done
elif command -v ufw >/dev/null && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow "$PORT/tcp" >/dev/null && ufw allow "$GATE_PORT/tcp" >/dev/null && ufw allow "$DIRECT_PORT/tcp" >/dev/null && VIA=ufw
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
g = c["gate"]
m = {"public_url": g["public_url"], "port": g["port"], "auth": {"login_token": g["token"], "token_login": True}}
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

# --- Domain Center menusu (elle eklenen araclar dosyasi; giris anahtarli adres, 0600 root) ---
DC_OK=0
if [ -d /etc/agfo ] || [ -x /usr/local/sbin/agfo-dc-tools-sync ]; then
  install -d -m 0755 /etc/agfo
  python3 - "$DC_EXTRA" "$GATE_URL" <<'PY'
import json, os, sys
p, url = sys.argv[1:3]
try:
    items = json.load(open(p, encoding="utf-8"))
    if not isinstance(items, list):
        items = []
except (OSError, ValueError):
    items = []
items = [e for e in items if not (isinstance(e, dict) and str(e.get("agfo_slug", "")).startswith("agfo-remote"))]
base, tok = url.split("?t=", 1)
items.append({"server": "Netcup", "label": "Remote", "icon": "display", "url": base + "go?t=" + tok, "agfo_slug": "agfo-remote"})
fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w", encoding="utf-8") as f:
    json.dump(items, f, ensure_ascii=False, indent=1)
os.replace(p + ".tmp", p)
PY
  DC_OK=1
  [ -x /usr/local/sbin/agfo-dc-tools-sync ] && /usr/local/sbin/agfo-dc-tools-sync >/dev/null 2>&1 || true
fi

# --- paket arsivi ---
if [ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ]; then
  cp -f "$AGFO_PKG_ZIP" "/var/lib/agfo/packages/$SLUG/$SLUG-$APP_VERSION.zip"
elif command -v zip >/dev/null; then
  ( cd "$HERE" && zip -qr "/var/lib/agfo/packages/$SLUG/$SLUG-$APP_VERSION.zip" . -x '*__pycache__*' ) || true
fi

# --- Jitsi Meet: sesli/goruntulu gorusme ve toplanti (Docker, https://<meet_host>) ---
MEET_OK=0; MEET_DOCKER_PRE=1; MEET_CHILD_OURS=0; MEET_HOST=""; MEET_VER="stable-11509-2"
MEET_HOST="$(python3 -c "import json;print(json.load(open('$CFG/config.json')).get('meet',{}).get('host',''))")"
MEET_PORT="$(python3 -c "import json;print(json.load(open('$CFG/config.json')).get('meet',{}).get('web_port',18140))")"
MEET_DATA=/var/lib/agfo-remote-meet
# meet-ok: hub "Toplanti"yi bununla acar; hub bu bolumden once yeniden basladigi icin dosya ancak basarisizlikta silinir
MEET_FLAG="$DIR/gate/meet-ok"; rm -f "$CFG/meet-ok"   # eski yer (hub okuyamiyordu)
[ "${AGFO_RMT_MEET:-1}" = 1 ] || rm -f "$MEET_FLAG"
if [ "${AGFO_RMT_MEET:-1}" = 1 ] && [ -n "$MEET_HOST" ] && command -v apt-get >/dev/null; then
  MASTER="${MEET_HOST#*.}"
  MVH="/usr/local/lsws/conf/vhosts/$MEET_HOST/vhost.conf"
  # 1) alt alan adi: CyberPanel (OLS sanal sunucu + PowerDNS A kaydi) ve Let's Encrypt sertifikasi
  if [ ! -f "$MVH" ] && command -v cyberpanel >/dev/null && [ -d "/usr/local/lsws/conf/vhosts/$MASTER" ]; then
    MP="$(cat /etc/cyberpanel/mysqlPassword 2>/dev/null || true)"
    MOWNER="$(mysql -uroot -p"$MP" -N -e "select a.userName from cyberpanel.websiteFunctions_websites w join cyberpanel.loginSystem_administrator a on a.id=w.admin_id where w.domain='$MASTER'" 2>/dev/null | head -1 || true)"
    MPHP="$(mysql -uroot -p"$MP" -N -e "select phpSelection from cyberpanel.websiteFunctions_websites where domain='$MASTER'" 2>/dev/null | head -1 | sed 's/PHP //' || true)"
    say "Jitsi: $MEET_HOST alt alan adi aciliyor (sahip ${MOWNER:-admin}, PHP ${MPHP:-8.3})"
    cyberpanel createChild --masterDomain "$MASTER" --childDomain "$MEET_HOST" --owner "${MOWNER:-admin}" --php "${MPHP:-8.3}" </dev/null >"$CFG/meet-child.log" 2>&1 || true
    if [ -f "$MVH" ]; then date -Iseconds > "$CFG/meet-child-ours"; else tail -5 "$CFG/meet-child.log"; say "UYARI: $MEET_HOST alt alan adi acilamadi"; fi
  fi
  [ -f "$CFG/meet-child-ours" ] && MEET_CHILD_OURS=1
  # CyberPanel LE alamazsa kendinden imzali sertifika koyar: o durumda yeniden dene
  if [ -f "$MVH" ] && ! openssl x509 -in "/etc/letsencrypt/live/$MEET_HOST/fullchain.pem" -noout -issuer 2>/dev/null | grep -q "Let's Encrypt"; then
    cyberpanel issueSSL --domainName "$MEET_HOST" </dev/null >>"$CFG/meet-child.log" 2>&1 || true
    MEET_SSL_NEW=1
  fi
  # 2) Docker (resmi depo); yoksa kurulur ve kaldirmada geri alinir
  if [ -f "$MVH" ]; then
    if ! command -v docker >/dev/null; then
      say "Jitsi: Docker kuruluyor"
      install -m 0755 -d /etc/apt/keyrings
      if curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/agfo-docker.asc </dev/null; then
        chmod a+r /etc/apt/keyrings/agfo-docker.asc
        echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/agfo-docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release; echo "$VERSION_CODENAME") stable" > /etc/apt/sources.list.d/agfo-docker.list
        if apt-get update -qq </dev/null >/dev/null 2>&1 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
             docker-ce docker-ce-cli containerd.io docker-compose-plugin </dev/null >"$CFG/meet-docker.log" 2>&1; then
          date -Iseconds > "$CFG/meet-docker-ours"
        else
          tail -5 "$CFG/meet-docker.log"; say "UYARI: Docker kurulamadi"
        fi
      fi
    fi
    [ -f "$CFG/meet-docker-ours" ] && MEET_DOCKER_PRE=0
  fi
  # 3) docker-jitsi-meet (surum sabit), ayarlar her kurulumda yeniden yazilir; parolalar config.json'da kalir
  if [ -f "$MVH" ] && command -v docker >/dev/null; then
    systemctl enable --now docker </dev/null >/dev/null 2>&1 || true
    MD="$DIR/meet"
    if [ "$(cat "$MD/.version" 2>/dev/null)" != "$MEET_VER" ]; then
      TMPM="$(mktemp -d)"
      if curl -fsSL "https://codeload.github.com/jitsi/docker-jitsi-meet/tar.gz/refs/tags/$MEET_VER" -o "$TMPM/m.tgz" </dev/null && tar xzf "$TMPM/m.tgz" -C "$TMPM"; then
        rm -rf "$MD"; mkdir -p "$MD"; cp -a "$TMPM"/docker-jitsi-meet-*/. "$MD/"; echo "$MEET_VER" > "$MD/.version"
      else
        say "UYARI: docker-jitsi-meet indirilemedi"
      fi
      rm -rf "$TMPM"
    fi
    if [ -f "$MD/docker-compose.yml" ]; then
      PUB_IP="$(dig +short A "$MEET_HOST" 2>/dev/null | grep -E '^[0-9.]+$' | head -1 || true)"
      [ -n "$PUB_IP" ] || PUB_IP="$(dig +short A "$MASTER" 2>/dev/null | grep -E '^[0-9.]+$' | head -1 || true)"
      [ -n "$PUB_IP" ] || PUB_IP="$(hostname -I | awk '{print $1}' || true)"
      install -d -m 0750 "$MEET_DATA"
      for d in web web/custom-ca storage/web storage/transcripts storage/prosody tmp/web-load-test transcripts prosody/config prosody/prosody-plugins-custom prosody/custom-ca \
               jicofo jicofo/custom-ca jvb jvb/custom-ca jigasi jibri; do mkdir -p "$MEET_DATA/$d"; done
      # AGFO markasi: Jitsi adi, filigran, uygulama tanitimi kapali; baslik ve simge AGFO
      mkdir -p "$MEET_DATA/web/nginx"
      BRAND_OLD="$(cat "$MEET_DATA/web/custom-config.js" "$MEET_DATA/web/custom-interface_config.js" "$MEET_DATA/web/nginx/custom-meet.conf" "$MEET_DATA/web/agfo-favicon.svg" "$MEET_DATA/web/agfo-kapat.html" 2>/dev/null | sha256sum || true)"
      install -m 0644 "$DIR/app/meet/custom-config.js" "$DIR/app/meet/custom-interface_config.js" "$DIR/app/meet/agfo-favicon.svg" "$DIR/app/meet/agfo-kapat.html" "$MEET_DATA/web/"
      install -m 0644 "$DIR/app/meet/custom-meet.conf" "$MEET_DATA/web/nginx/"
      BRAND_NEW="$(cat "$MEET_DATA/web/custom-config.js" "$MEET_DATA/web/custom-interface_config.js" "$MEET_DATA/web/nginx/custom-meet.conf" "$MEET_DATA/web/agfo-favicon.svg" "$MEET_DATA/web/agfo-kapat.html" 2>/dev/null | sha256sum || true)"
      chown -R 1000:1000 "$MEET_DATA"   # kapsayicilar uid 1000 ile calisir
      python3 - "$CFG/config.json" "$MD/.env" "$MEET_DATA" "$MEET_PORT" "$MEET_HOST" "$PUB_IP" <<'PY'
import json, os, sys
cp, envp, data, port, host, ip = sys.argv[1:7]
mt = json.load(open(cp))["meet"]
env = {
  "CONFIG": data, "HTTP_PORT": "127.0.0.1:%s" % port, "HTTPS_PORT": "127.0.0.1:%d" % (int(port) + 1),
  "TZ": "Europe/Istanbul", "PUBLIC_URL": "https://" + host, "JVB_ADVERTISE_IPS": ip, "JVB_PORT": "10000",
  "JICOFO_REST_PORT": str(int(port) + 2), "JVB_COLIBRI_PORT": str(int(port) + 3),
  "ENABLE_LETSENCRYPT": "0", "ENABLE_HTTP_REDIRECT": "0", "ENABLE_XMPP_WEBSOCKET": "1", "ENABLE_COLIBRI_WEBSOCKET": "1",
  "ENABLE_AUTH": "1", "ENABLE_GUESTS": "1", "AUTH_TYPE": "jwt", "JWT_APP_ID": mt["app_id"], "JWT_APP_SECRET": mt["secret"],
  "JWT_ACCEPTED_ISSUERS": mt["app_id"], "JWT_ACCEPTED_AUDIENCES": mt["app_id"], "JWT_ALLOW_EMPTY": "0",
  "ENABLE_LOBBY": "1", "ENABLE_PREJOIN_PAGE": "1", "ENABLE_RECORDING": "0", "ENABLE_TRANSCRIPTIONS": "0",
  "DEFAULT_LANGUAGE": "tr", "ENABLE_WELCOME_PAGE": "0", "ENABLE_CLOSE_PAGE": "0",
  "RESTART_POLICY": "unless-stopped",
}
env.update(mt["passwords"])
with open(envp + ".tmp", "w") as fh:
    fh.write("# AGFO Remote tarafindan uretilir; elle degistirmeyin\n")
    for k, v in env.items():
        fh.write("%s=%s\n" % (k, v))
os.chmod(envp + ".tmp", 0o600)
os.replace(envp + ".tmp", envp)
PY
      say "Jitsi: kapsayicilar baslatiliyor (ilk kurulumda imajlar iner)"
      # prosody saglikli olmadan digerleri baslamayabilir: gerekirse bir kez daha "up"
      for attempt in 1 2 3; do
        ( cd "$MD" && docker compose -p agfo-meet --env-file .env up -d --remove-orphans ) </dev/null >>"$CFG/meet-up.log" 2>&1 || true
        for i in $(seq 1 30); do
          [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$MEET_PORT/" || true)" = 200 ] && { MEET_OK=1; break; }
          sleep 3
        done
        [ "$MEET_OK" = 1 ] && break
      done
      if [ "$MEET_OK" = 1 ] && [ "$BRAND_OLD" != "$BRAND_NEW" ]; then
        ( cd "$MD" && docker compose -p agfo-meet --env-file .env restart web ) </dev/null >>"$CFG/meet-up.log" 2>&1 || true
        sleep 5
      fi
      [ "$MEET_OK" = 1 ] || { tail -8 "$CFG/meet-up.log"; say "UYARI: Jitsi web yanit vermiyor"; }
    fi
  fi
  # 4) medya portu (UDP 10000) ve OLS vekili
  if [ "$MEET_OK" = 1 ]; then
    if command -v firewall-cmd >/dev/null && firewall-cmd --state >/dev/null 2>&1; then
      firewall-cmd --permanent --add-port=10000/udp >/dev/null 2>&1 && firewall-cmd --reload >/dev/null 2>&1 || true
    fi
    MVH_BEFORE="$(sha256sum "$MVH" | cut -c1-64)"
    python3 - "$MVH" "$MEET_PORT" <<'PY'
import os, re, sys
p, port = sys.argv[1:3]
t = open(p).read()
t = re.sub(r"\n?# agfo-remote-meet:start.*?# agfo-remote-meet:end\n?", "\n", t, flags=re.S)
block = """
# agfo-remote-meet:start
extprocessor agforemotemeet {
  type                    proxy
  address                 http://127.0.0.1:%s
  maxConns                300
  pcKeepAliveTimeout      600
  initTimeout             60
  retryTimeout            0
  respBuffer              0
}

context / {
  type                    proxy
  handler                 agforemotemeet
  addDefaultCharset       off
}

websocket /xmpp-websocket {
  address                 127.0.0.1:%s
}

websocket /colibri-ws/ {
  address                 127.0.0.1:%s
}
# agfo-remote-meet:end
""" % (port, port, port)
# CyberPanel'in kok baglamini (context /) cikar; vekil kokten sunar
t = re.sub(r"\ncontext / \{[^}]*\}\n", "\n", t)
st = os.stat(p)
open(p + ".tmp", "w").write(t.rstrip("\n") + "\n" + block)
os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid)
os.replace(p + ".tmp", p)
PY
    if [ "$MVH_BEFORE" != "$(sha256sum "$MVH" | cut -c1-64)" ] || [ -n "${MEET_SSL_NEW:-}" ]; then
      /usr/local/lsws/bin/lswsctrl restart >/dev/null 2>&1 || systemctl restart lsws
      sleep 3
    fi
    code="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$MEET_HOST:443:127.0.0.1" "https://$MEET_HOST/" || true)"
    if [ "$code" = 200 ]; then
      if [ ! -f "$MEET_FLAG" ]; then date -Iseconds > "$MEET_FLAG"; chmod 644 "$MEET_FLAG"; systemctl restart "$SLUG-hub"; fi   # ilk kez: programlar Toplanti'yi gorsun
    else MEET_OK=0; say "UYARI: https://$MEET_HOST yanit vermiyor ($code)"; fi
  fi
  [ "$MEET_OK" = 1 ] || rm -f "$MEET_FLAG"
fi

# --- Vikunja: is takibi / proje yonetimi (Docker, https://<tasks_host>) ---
TASKS_OK=0; TASKS_CHILD_OURS=0; TASKS_VER="2.8.0"
TASKS_HOST="$(python3 -c "import json;print(json.load(open('$CFG/config.json')).get('tasks',{}).get('host',''))")"
TASKS_PORT="$(python3 -c "import json;print(json.load(open('$CFG/config.json')).get('tasks',{}).get('port',18144))")"
TASKS_DATA=/var/lib/agfo-remote-is
TASKS_FLAG="$DIR/gate/tasks-ok"
[ "${AGFO_RMT_TASKS:-1}" = 1 ] || rm -f "$TASKS_FLAG"
if [ "${AGFO_RMT_TASKS:-1}" = 1 ] && [ -n "$TASKS_HOST" ] && command -v docker >/dev/null; then
  TMASTER="${TASKS_HOST#*.}"
  TVH="/usr/local/lsws/conf/vhosts/$TASKS_HOST/vhost.conf"
  if [ ! -f "$TVH" ] && command -v cyberpanel >/dev/null && [ -d "/usr/local/lsws/conf/vhosts/$TMASTER" ]; then
    MP="$(cat /etc/cyberpanel/mysqlPassword 2>/dev/null || true)"
    TOWNER="$(mysql -uroot -p"$MP" -N -e "select a.userName from cyberpanel.websiteFunctions_websites w join cyberpanel.loginSystem_administrator a on a.id=w.admin_id where w.domain='$TMASTER'" 2>/dev/null | head -1 || true)"
    TPHP="$(mysql -uroot -p"$MP" -N -e "select phpSelection from cyberpanel.websiteFunctions_websites where domain='$TMASTER'" 2>/dev/null | head -1 | sed 's/PHP //' || true)"
    say "Vikunja: $TASKS_HOST alt alan adi aciliyor"
    cyberpanel createChild --masterDomain "$TMASTER" --childDomain "$TASKS_HOST" --owner "${TOWNER:-admin}" --php "${TPHP:-8.3}" </dev/null >"$CFG/is-child.log" 2>&1 || true
    if [ -f "$TVH" ]; then date -Iseconds > "$CFG/is-child-ours"; else tail -5 "$CFG/is-child.log"; say "UYARI: $TASKS_HOST alt alan adi acilamadi"; fi
  fi
  [ -f "$CFG/is-child-ours" ] && TASKS_CHILD_OURS=1
  # yeni alan adinin DNS'i yayilana kadar Let's Encrypt basarisiz olabilir: birkac kez dene
  for i in 1 2 3 4; do
    [ -f "$TVH" ] || break
    openssl x509 -in "/etc/letsencrypt/live/$TASKS_HOST/fullchain.pem" -noout -issuer 2>/dev/null | grep -q "Let's Encrypt" && break
    [ "$i" = 1 ] || sleep 30
    cyberpanel issueSSL --domainName "$TASKS_HOST" </dev/null >>"$CFG/is-child.log" 2>&1 || true
    TASKS_SSL_NEW=1
  done
  if [ -f "$TVH" ]; then
    TD="$DIR/is"; mkdir -p "$TD" "$TASKS_DATA/files" "$TASKS_DATA/db"
    chown -R 1000:1000 "$TASKS_DATA"; chmod 0750 "$TASKS_DATA"
    install -d -m 0755 "$TASKS_DATA/brand" "$TD/agfo"
    install -m 0644 "$DIR/app/is/logo.svg" "$DIR/app/is/logo-dark.svg" "$DIR/app/is/icon-512.png" "$DIR/app/is/icon-180.png" "$DIR/app/is/favicon.ico" "$DIR/app/is/agfo.css" "$DIR/app/is/agfo.js" "$TD/agfo/"
    rm -rf "$TD/agfo/pano"; cp -a "$DIR/app/is/pano" "$TD/agfo/pano"; chmod -R a+rX "$TD/agfo"
    # AGFO Remote'un Pano sayfasi icin Edge WebView2 kutuphaneleri (NuGet'ten, surum degisince)
    WV_VER="1.0.3124.44"
    if [ "$(cat "$TD/agfo/webview/surum.txt" 2>/dev/null)" != "$WV_VER" ]; then
      python3 - "$WV_VER" "$TD/agfo/webview" >"$CFG/webview.log" 2>&1 <<'PY' || say "UYARI: WebView2 kutuphanesi indirilemedi (Remote eski Pano sayfasini kullanir)"
import io, os, re, shutil, sys, urllib.request, zipfile
ver, out = sys.argv[1:3]
data = urllib.request.urlopen("https://www.nuget.org/api/v2/package/Microsoft.Web.WebView2/" + ver, timeout=120).read()
z = zipfile.ZipFile(io.BytesIO(data))
names = z.namelist()
want = {}
for dll in ("Microsoft.Web.WebView2.Core.dll", "Microsoft.Web.WebView2.Wpf.dll"):
    c = sorted(n for n in names if re.match(r"lib/net4[0-9]*/" + re.escape(dll) + "$", n))
    if not c: raise SystemExit("bulunamadi: " + dll)
    want[dll] = c[-1]
for a in ("win-x64", "win-x86", "win-arm64"):
    n = "runtimes/%s/native/WebView2Loader.dll" % a
    if n not in names: raise SystemExit("bulunamadi: " + n)
    want[n] = n
tmp = out + ".yeni"
shutil.rmtree(tmp, ignore_errors=True)
for dest, src in want.items():
    p = os.path.join(tmp, dest); os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "wb") as f: f.write(z.read(src))
open(os.path.join(tmp, "surum.txt"), "w").write(ver + "\n")
shutil.rmtree(out, ignore_errors=True); os.rename(tmp, out)
print("webview", ver, "hazir:", sorted(want.values()))
PY
      chmod -R a+rX "$TD/agfo/webview" 2>/dev/null || true
    fi
    install -m 0644 "$DIR/app/is/nginx.conf" "$TD/nginx.conf"
    install -m 0644 "$DIR/app/is/agfo-proxy.inc" "$TD/agfo-proxy.inc"
    TASKS_IPORT=$((TASKS_PORT + 1))
    python3 - "$CFG/config.json" "$TD/docker-compose.yml" "$TASKS_VER" "$TASKS_PORT" "$TASKS_HOST" "$TASKS_DATA" "$TASKS_IPORT" <<'PY'
import json, os, sys
cp, out, ver, port, host, data, iport = sys.argv[1:8]
tk = json.load(open(cp))["tasks"]
env = {
    "VIKUNJA_SERVICE_PUBLICURL": "https://%s/" % host,
    "VIKUNJA_SERVICE_SECRET": tk["secret"],
    "VIKUNJA_SERVICE_JWTSECRET": tk["secret"],
    "VIKUNJA_SERVICE_ENABLEREGISTRATION": "false",
    "VIKUNJA_SERVICE_TIMEZONE": "Europe/Istanbul",
    "VIKUNJA_DEFAULTSETTINGS_TIMEZONE": "Europe/Istanbul",
    "VIKUNJA_DEFAULTSETTINGS_LANGUAGE": "tr-TR",
    "VIKUNJA_DEFAULTSETTINGS_WEEK_START": "1",
    "VIKUNJA_DATABASE_TYPE": "sqlite",
    "VIKUNJA_DATABASE_PATH": "/db/vikunja.db",
}
lines = ["services:",
         "  vikunja:", "    image: vikunja/vikunja:%s" % ver, "    container_name: agfo-is", "    restart: unless-stopped",
         "    ports:", "      - \"127.0.0.1:%s:3456\"" % iport,
         "    volumes:", "      - %s/files:/app/vikunja/files" % data, "      - %s/db:/db" % data,
         "    environment:"]
for k, v in env.items():
    lines.append("      %s: %s" % (k, json.dumps(v)))
lines += ["  web:", "    image: nginx:1.27-alpine", "    container_name: agfo-is-web", "    restart: unless-stopped",
          "    depends_on: [vikunja]",
          "    ports:", "      - \"127.0.0.1:%s:80\"" % port,
          "    volumes:",
          "      - ./nginx.conf:/etc/nginx/conf.d/default.conf:ro",
          "      - ./agfo-proxy.inc:/etc/nginx/conf.d/agfo-proxy.inc:ro",
          "      - ./agfo:/usr/share/nginx/agfo:ro",
          "      - %s/brand:/usr/share/nginx/brand:ro" % data]
open(out + ".tmp", "w").write("\n".join(lines) + "\n")
os.chmod(out + ".tmp", 0o600); os.replace(out + ".tmp", out)
PY
    TWEB_OLD="$(cat "$TD/nginx.conf" "$TD/agfo-proxy.inc" 2>/dev/null | sha256sum)"
    ( cd "$TD" && docker compose -p agfo-is up -d --remove-orphans ) </dev/null >"$CFG/is-up.log" 2>&1 || true
    for i in $(seq 1 30); do
      [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$TASKS_IPORT/api/v1/info" || true)" = 200 ] && break
      sleep 2
    done
    # AGFO markasi: arayuz metinleri ve logo (surum sabit; her kurulumda yeniden uretilir)
    python3 "$DIR/app/is/brand.py" "http://127.0.0.1:$TASKS_IPORT" "$TASKS_DATA/brand" >>"$CFG/is-up.log" 2>&1 || say "UYARI: AGFO markasi uygulanamadi"
    # brand klasoru yeniden olusturuldu: nginx'in bagli klasoru gormesi icin yeniden baslat
    ( cd "$TD" && docker compose -p agfo-is restart web ) </dev/null >>"$CFG/is-up.log" 2>&1 || true
    for i in $(seq 1 30); do
      [ "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:$TASKS_PORT/api/v1/info" || true)" = 200 ] && { TASKS_OK=1; break; }
      sleep 2
    done
    [ "$TASKS_OK" = 1 ] || { tail -8 "$CFG/is-up.log"; docker logs --tail 10 agfo-is 2>&1 | tail -10; say "UYARI: Vikunja yanit vermiyor"; }
    # ilk yonetici hesabi (parola $CFG/is-admin.txt; yalnizca root okur)
    if [ "$TASKS_OK" = 1 ] && [ ! -f "$CFG/is-admin.txt" ]; then
      TU="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['tasks']['admin_user'])")"
      TE="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['tasks']['admin_email'])")"
      TPW="$(python3 -c "import secrets;print(secrets.token_urlsafe(12))")"
      if docker exec agfo-is /app/vikunja/vikunja user create -u "$TU" -e "$TE" -p "$TPW" </dev/null >"$CFG/is-user.log" 2>&1; then
        umask 077; printf 'adres: https://%s\nkullanici: %s\nparola: %s\n' "$TASKS_HOST" "$TU" "$TPW" > "$CFG/is-admin.txt"
        say "Vikunja: ilk hesap olusturuldu ($TU) -> $CFG/is-admin.txt"
      else tail -3 "$CFG/is-user.log"; say "UYARI: Vikunja ilk hesap olusturulamadi"; fi
    fi
  fi
  if [ "$TASKS_OK" = 1 ] && [ -f "$CFG/is-admin.txt" ]; then
    # AGFO Pano: "Pano" projesi ve "AGFO" ekibi; kisi ekleme komutu
    python3 "$DIR/app/is/pano_setup.py" kur "$CFG" "http://127.0.0.1:$TASKS_IPORT" 2>&1 | sed "s/^/[$SLUG] Pano: /" || true
    cat > /usr/local/bin/agfo-pano-kisi <<EOS
#!/bin/sh
# AGFO Pano'ya kisi ekler: agfo-pano-kisi <kullanici> <e-posta> [ad soyad]
exec python3 "$DIR/app/is/pano_setup.py" kisi "$CFG" "http://127.0.0.1:$TASKS_IPORT" "\$@"
EOS
    chmod 0750 /usr/local/bin/agfo-pano-kisi
    # ortak takvim (Google Takvim "URL ile ekle"): 10 dakikada bir yenilenir
    ICS_SECRET="$(python3 -c "import json;print(json.load(open('$CFG/config.json'))['tasks']['ics_secret'])")"
    install -d -m 0755 "$TD/agfo/takvim"
    find "$TD/agfo/takvim" -name '*.ics' ! -name "$ICS_SECRET.ics" -delete 2>/dev/null || true
    cat > /etc/systemd/system/agfo-remote-pano-ics.service <<EOS
[Unit]
Description=AGFO Pano ortak takvim (ICS)
After=docker.service
[Service]
Type=oneshot
ExecStart=-/usr/bin/python3 $DIR/app/is/pano_excel.py $CFG http://127.0.0.1:$TASKS_IPORT https://$TASKS_HOST senkron
ExecStart=/usr/bin/python3 $DIR/app/is/pano_ics.py $CFG http://127.0.0.1:$TASKS_IPORT $TD/agfo/takvim/$ICS_SECRET.ics https://$TASKS_HOST
EOS
    cat > /usr/local/bin/agfo-pano-excel <<EOS
#!/bin/sh
# AGFO Pano <-> Excel: agfo-pano-excel giris | ayar <client_id> <link> | esle "Ad Soyad" kullanici | esleme | senkron
exec python3 "$DIR/app/is/pano_excel.py" "$CFG" "http://127.0.0.1:$TASKS_IPORT" "https://$TASKS_HOST" "\$@"
EOS
    chmod 0750 /usr/local/bin/agfo-pano-excel
    cat > /etc/systemd/system/agfo-remote-pano-ics.timer <<EOS
[Unit]
Description=AGFO Pano ortak takvim yenileme
[Timer]
OnBootSec=2min
OnUnitActiveSec=10min
[Install]
WantedBy=timers.target
EOS
    systemctl daemon-reload
    systemctl enable --now agfo-remote-pano-ics.timer >/dev/null 2>&1 || true
    systemctl start agfo-remote-pano-ics.service >/dev/null 2>&1 || say "UYARI: ortak takvim uretilemedi"
    printf '%s\n' "https://$TASKS_HOST/agfo/takvim/$ICS_SECRET.ics" > "$CFG/pano-takvim.txt"; chmod 600 "$CFG/pano-takvim.txt"
  fi
  if [ "$TASKS_OK" = 1 ]; then
    TVH_BEFORE="$(sha256sum "$TVH" | cut -c1-64)"
    python3 - "$TVH" "$TASKS_PORT" <<'PY'
import os, re, sys
p, port = sys.argv[1:3]
t = open(p).read()
t = re.sub(r"\n?# agfo-remote-is:start.*?# agfo-remote-is:end\n?", "\n", t, flags=re.S)
block = """
# agfo-remote-is:start
extprocessor agforemoteis {
  type                    proxy
  address                 http://127.0.0.1:%s
  maxConns                100
  pcKeepAliveTimeout      60
  initTimeout             60
  retryTimeout            0
  respBuffer              0
}

context / {
  type                    proxy
  handler                 agforemoteis
  addDefaultCharset       off
}
# agfo-remote-is:end
""" % port
t = re.sub(r"\ncontext / \{[^}]*\}\n", "\n", t)
st = os.stat(p)
open(p + ".tmp", "w").write(t.rstrip("\n") + "\n" + block)
os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid)
os.replace(p + ".tmp", p)
PY
    if [ "$TVH_BEFORE" != "$(sha256sum "$TVH" | cut -c1-64)" ] || [ -n "${TASKS_SSL_NEW:-}" ]; then
      /usr/local/lsws/bin/lswsctrl restart >/dev/null 2>&1 || systemctl restart lsws
      sleep 3
    fi
    code="$(curl -s -o /dev/null -w '%{http_code}' --resolve "$TASKS_HOST:443:127.0.0.1" "https://$TASKS_HOST/api/v1/info" || true)"
    if [ "$code" = 200 ]; then
      [ -f "$TASKS_FLAG" ] || { date -Iseconds > "$TASKS_FLAG"; chmod 644 "$TASKS_FLAG"; }
    else TASKS_OK=0; say "UYARI: https://$TASKS_HOST yanit vermiyor ($code)"; fi
  fi
  [ "$TASKS_OK" = 1 ] || rm -f "$TASKS_FLAG"
fi

# --- manifest ---
MX_HAS=0; [ -f /etc/systemd/system/agfo-remote-matrix.service ] && MX_HAS=1
MEET_HAS=0; [ -f "$DIR/meet/docker-compose.yml" ] && MEET_HAS=1
TASKS_HAS=0; [ -f "$DIR/is/docker-compose.yml" ] && TASKS_HAS=1
export DIRECT_PORT
python3 - "$MANIFEST" "$APP_VERSION" "$PORT" "$VIA" "$MENU_OK" "$NODE_VER" "$MC_VER" "$GATE_PORT" "$DC_OK" "$([ $EMBED_OK = 1 ] && echo "$EMBED_HOST")" "$MX_HAS" "$MX_PKG_PRE" "$MX_VER" "$MEET_HAS" "$MEET_HOST" "$MEET_DOCKER_PRE" "$MEET_CHILD_OURS" "$MEET_VER" "$TASKS_HAS" "$TASKS_HOST" "$TASKS_CHILD_OURS" "$TASKS_VER" <<'PY'
import json, os, sys, datetime
p, ver, port, via, menu, nodev, mcv, gport, dc, embed, mxhas, mxpre, mxver, meethas, meethost, dockpre, childours, meetver, tkhas, tkhost, tkchild, tkver = sys.argv[1:23]
m = {"slug": "agfo-remote", "version": ver, "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
     "server": "netcup",
     "paths": ["/opt/agfo-remote"],
     "units": ["agfo-remote.service", "agfo-remote-gate.service", "agfo-remote-hub.service", "agfo-remote-apply.path", "agfo-remote-apply.service", "agfo-remote-certwatch.service", "agfo-remote-certwatch.timer"],
     "ports": [{"port": int(port), "via": via}, {"port": int(gport), "via": via}, {"port": int(os.environ.get("DIRECT_PORT") or 8833), "via": via}] if via else [],
     "users": ["agfo-remote"],
     "files_added": ["/etc/systemd/system/agfo-remote.service", "/etc/systemd/system/agfo-remote-gate.service", "/etc/systemd/system/agfo-remote-hub.service",
                     "/etc/systemd/system/agfo-remote-apply.path", "/etc/systemd/system/agfo-remote-apply.service", "/etc/systemd/system/agfo-remote-certwatch.service",
                     "/etc/systemd/system/agfo-remote-certwatch.timer", "/root/agfo-remote-credentials.txt"]
                    + (["/usr/local/CyberCP/baseTemplate/templatetags/agfo_remote_menu.py",
                        "/var/lib/agfo/menu.d/agfo-remote.json", "/var/lib/agfo/remote-menu/access.json"] if menu == "1" else []),
     "directories_added": ["/var/lib/agfo/remote-menu"] if menu == "1" else [],
     "files_patched": ([{"path": "/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html",
                        "marker": "agfo-menu:agfo-remote"}] if menu == "1" else [])
                      + ([{"path": "/usr/local/lsws/conf/vhosts/%s/vhost.conf" % embed, "marker": "agfo-remote-embed"} for embed in (embed, os.environ.get("PANEL_HOST")) if embed]),
     "entries_added": [{"path": "/etc/agfo/dc-extra-links.json", "key": "agfo_slug", "value": v} for v in ("agfo-remote",)] if dc == "1" else [],
     "packages": [], "cron": [],
     "menu": "/var/lib/agfo/menu.d/agfo-remote.json", "shared": [],
     "upstream": {"node": nodev, "meshcentral": mcv}}
if mxhas == "1":
    m["units"].append("agfo-remote-matrix.service")
    m["files_added"] += ["/etc/systemd/system/agfo-remote-matrix.service", "/etc/apt/sources.list.d/agfo-continuwuity.list", "/etc/apt/keyrings/agfo-continuwuity.asc"]
    m["paths"].append("/var/lib/agfo-remote-matrix")
    m["packages"] = [{"name": "continuwuity", "preexisting": mxpre == "1"}]
    m["upstream"]["continuwuity"] = mxver
if meethas == "1":
    m["paths"].append("/var/lib/agfo-remote-meet")
    m["ports"].append({"port": 10000, "proto": "udp", "via": "firewalld"})
    m["files_patched"].append({"path": "/usr/local/lsws/conf/vhosts/%s/vhost.conf" % meethost, "marker": "agfo-remote-meet"})
    m["docker"] = {"project": "agfo-meet", "dir": "/opt/agfo-remote/meet"}
    m["packages"].append({"name": "docker-ce", "preexisting": dockpre == "1"})
    if dockpre != "1":
        m["files_added"] += ["/etc/apt/sources.list.d/agfo-docker.list", "/etc/apt/keyrings/agfo-docker.asc"]
    if childours == "1":
        m["child_domain"] = meethost
    m["upstream"]["docker-jitsi-meet"] = meetver
if tkhas == "1":
    m["paths"].append("/var/lib/agfo-remote-is")
    m["files_patched"].append({"path": "/usr/local/lsws/conf/vhosts/%s/vhost.conf" % tkhost, "marker": "agfo-remote-is"})
    m["docker_is"] = {"project": "agfo-is", "dir": "/opt/agfo-remote/is"}
    if tkchild == "1":
        m["is_child_domain"] = tkhost
    m["upstream"]["vikunja"] = tkver
    m["files_added"] += ["/usr/local/bin/agfo-pano-kisi", "/usr/local/bin/agfo-pano-excel"]
    m["files_added"] += ["/etc/systemd/system/agfo-remote-pano-ics.service", "/etc/systemd/system/agfo-remote-pano-ics.timer"]
    m["units"] += ["agfo-remote-pano-ics.timer", "agfo-remote-pano-ics.service"]
os.makedirs(os.path.dirname(p), exist_ok=True)
open(p, "w").write(json.dumps(m, indent=1))
os.chmod(p, 0o600)
PY

echo "============================================================"
echo " AGFO Remote $APP_VERSION (MeshCentral $MC_VER, Node $NODE_VER)"
echo " Panel      : $PUBLIC_URL  (giris anahtari olmadan 404 doner)"
echo " Giris      : token'li menu linki -> tek kullanimlik jeton (sifre/2FA sorulmaz), gecit portu $GATE_PORT"
echo " Dogrulama  : $SEC_MODE (AGFO Remote panelinden degistirilir)"
echo " Menu       : tek link -> AGFO Remote paneli (Uygulama, Bilgisayarlar, ayarlar; MeshCentral dugmesi)"
echo " Uygulama   : panel -> Uygulama -> Indir -> herkes ayni AGFO-Remote.zip -> kur.bat (hub: wss://$EMBED_HOST/hub)"
echo " Gorusme    : $([ $MEET_OK = 1 ] && echo "Jitsi Meet https://$MEET_HOST (UDP 10000)" || echo 'Jitsi yok')"
echo " Takvim     : $(cat "$CFG/pano-takvim.txt" 2>/dev/null || echo yok) (Google Takvim -> URL ile ekle; gizli tutun)"
echo " Pano       : $([ $TASKS_OK = 1 ] && echo "AGFO Pano https://$TASKS_HOST/pano/ (ilk hesap: $CFG/is-admin.txt; kisi ekleme: agfo-pano-kisi <kullanici> <e-posta>)" || echo 'Pano yok')"
echo " Mesajlasma : $([ $MX_OK = 1 ] && echo "Matrix (Continuwuity ${MX_VER:-?}) https://$EMBED_HOST/_matrix" || echo 'Matrix yok; mesajlar hub uzerinden')"
echo " Domain Center: $([ $EMBED_OK = 1 ] && echo "icinde acilir (https://$EMBED_HOST)" || echo 'yeni sekmede acilir')"
echo " Menu       : CyberPanel $([ $MENU_OK = 1 ] && echo 'var (yalnizca yonetici)' || echo 'yok') · Domain Center $([ $DC_OK = 1 ] && echo var || echo yok)"
[ -n "$NEWPW" ] && echo " Ilk giris  : $CRED  (ilk giriste 2FA kurulumu zorunlu)"
[ -z "$VIA" ] && echo " UYARI: port $PORT/$GATE_PORT sunucu icinde acilmadi (firewalld/ufw yok); dis guvenlik duvarinda acin."
echo " Kaldirma   : bash /opt/agfo-remote/uninstall.sh"
echo "============================================================"
