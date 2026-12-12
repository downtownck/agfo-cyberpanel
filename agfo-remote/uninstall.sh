#!/bin/bash
# AGFO Remote kaldirma. Manifeste gore calisir; varsayilan TAM kaldirmadir.
#   AGFO_KEEP_CONFIG=1        ayarlari ve MeshCentral verisini (cihazlar, kullanicilar) birak
#   AGFO_UNINSTALL_BACKUP=1   once ayar + veriyi /root altina tar.gz olarak yedekle
#   AGFO_PURGE_ARCHIVE=1      sunucudaki paket arsivini de sil
# Not: Windows PC'lerdeki ajanlar bu betikle kaldirilmaz; once panelden kaldirin.
set -uo pipefail
SLUG="agfo-remote"
DIR=/opt/agfo-remote
MANIFEST="/var/lib/agfo/installed/$SLUG.json"
TPL=/usr/local/CyberCP/baseTemplate/templates/baseTemplate/index.html
[ "$(id -u)" = 0 ] || { echo "root gerekli"; exit 1; }
VER="$(cat "$DIR/VERSION" 2>/dev/null || echo 0)"

# menu
rm -f "/var/lib/agfo/menu.d/$SLUG.json"
if [ -f "$TPL" ] && grep -q "agfo-menu:$SLUG:start" "$TPL"; then
  python3 - "$TPL" <<'PY'
import os, re, sys
p = sys.argv[1]; t = open(p, encoding="utf-8").read()
n = re.sub(r"\n?<!-- agfo-menu:agfo-remote:start -->.*?<!-- agfo-menu:agfo-remote:end -->", "", t, flags=re.S)
if n != t:
    st = os.stat(p); open(p + ".tmp", "w", encoding="utf-8").write(n)
    os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid); os.replace(p + ".tmp", p)
PY
fi
rm -f /usr/local/CyberCP/baseTemplate/templatetags/agfo_remote_menu.py
rm -rf /var/lib/agfo/remote-menu

# Domain Center kaydi (yalnizca bu aracin girdisi)
if [ -f /etc/agfo/dc-extra-links.json ]; then
  python3 - /etc/agfo/dc-extra-links.json <<'PY'
import json, os, sys
p = sys.argv[1]
try:
    items = json.load(open(p, encoding="utf-8"))
except (OSError, ValueError):
    sys.exit(0)
if isinstance(items, list):
    n = [e for e in items if not (isinstance(e, dict) and str(e.get("agfo_slug", "")).startswith("agfo-remote"))]
    if n != items:
        st = os.stat(p)
        fd = os.open(p + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, st.st_mode & 0o7777)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(n, f, ensure_ascii=False, indent=1)
        os.replace(p + ".tmp", p)
PY
  [ -x /usr/local/sbin/agfo-dc-tools-sync ] && /usr/local/sbin/agfo-dc-tools-sync >/dev/null 2>&1
fi

# Domain Center icinde acilis: vekil blogu
for VH in /usr/local/lsws/conf/vhosts/*/vhost.conf; do
  [ -f "$VH" ] && grep -q "agfo-remote-embed:start" "$VH" || continue
  python3 - "$VH" <<'PY'
import os, re, sys
p = sys.argv[1]; t = open(p).read()
n = re.sub(r"\n?# agfo-remote-embed:start.*?# agfo-remote-embed:end\n?", "\n", t, flags=re.S)
st = os.stat(p); open(p + ".tmp", "w").write(n)
os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid); os.replace(p + ".tmp", p)
PY
  RELOAD_LSWS=1
done
[ "${RELOAD_LSWS:-0}" = 1 ] && { /usr/local/lsws/bin/lswsctrl restart >/dev/null 2>&1 || systemctl restart lsws; }

# yedek
if [ "${AGFO_UNINSTALL_BACKUP:-0}" = 1 ] && [ -d "$DIR" ]; then
  B="/root/agfo-uninstall-$SLUG-$VER-$(date +%Y%m%d%H%M%S).tar.gz"
  tar czf "$B" -C / opt/agfo-remote/config opt/agfo-remote/mc/meshcentral-data var/lib/agfo-remote-matrix 2>/dev/null && chmod 600 "$B" && echo "[$SLUG] yedek: $B"
fi

# Matrix (Continuwuity): servis, veri, bu kurulumun ekledigi paket ve depo
systemctl disable --now agfo-remote-matrix >/dev/null 2>&1 || true
rm -f /etc/systemd/system/agfo-remote-matrix.service
MXPRE="$(python3 -c "import json,sys
try:
    m=json.load(open('$MANIFEST'))
    print(next((str(x.get('preexisting')) for x in m.get('packages',[]) if x.get('name')=='continuwuity'),'none'))
except Exception: print('none')" 2>/dev/null)"
if [ "$MXPRE" = "False" ] && dpkg -s continuwuity >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get purge -y -qq continuwuity >/dev/null 2>&1 || true
fi
rm -f /etc/apt/sources.list.d/agfo-continuwuity.list /etc/apt/keyrings/agfo-continuwuity.asc
[ "${AGFO_KEEP_CONFIG:-0}" = 1 ] || rm -rf /var/lib/agfo-remote-matrix

# Vikunja (is takibi): kapsayici, imaj, alt alan adi (kurulum actiysa), veri
ISINFO="$(python3 -c "import json
try:
    m=json.load(open('$MANIFEST'))
    vh=next((x['path'].split('/')[-2] for x in m.get('files_patched',[]) if x.get('marker')=='agfo-remote-is'),'')
    print(m.get('is_child_domain','') + '|' + vh)
except Exception: print('|')" 2>/dev/null)"
IFS='|' read -r ISCHILD ISVH <<<"$ISINFO"
if command -v docker >/dev/null && [ -f "$DIR/is/docker-compose.yml" ]; then
  ( cd "$DIR/is" && docker compose -p agfo-is down -v --rmi all ) </dev/null >/dev/null 2>&1 || true
fi
if [ -n "$ISVH" ] && [ -f "/usr/local/lsws/conf/vhosts/$ISVH/vhost.conf" ]; then
  python3 - "/usr/local/lsws/conf/vhosts/$ISVH/vhost.conf" <<'PY'
import os, re, sys
p = sys.argv[1]; t = open(p).read()
n = re.sub(r"\n?# agfo-remote-is:start.*?# agfo-remote-is:end\n?", "\n", t, flags=re.S)
st = os.stat(p); open(p + ".tmp", "w").write(n)
os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid); os.replace(p + ".tmp", p)
PY
  RELOAD_LSWS2=1
fi
if [ -n "$ISCHILD" ] && command -v cyberpanel >/dev/null; then
  cyberpanel deleteChild --childDomain "$ISCHILD" </dev/null >/dev/null 2>&1 || true
  RELOAD_LSWS2=1
fi
systemctl disable --now agfo-remote-pano-ics.timer >/dev/null 2>&1 || true
rm -f /usr/local/bin/agfo-pano-kisi /usr/local/bin/agfo-pano-excel /etc/systemd/system/agfo-remote-pano-ics.service /etc/systemd/system/agfo-remote-pano-ics.timer
systemctl daemon-reload >/dev/null 2>&1 || true
[ "${AGFO_KEEP_CONFIG:-0}" = 1 ] || rm -rf /var/lib/agfo-remote-is

# Jitsi Meet: kapsayicilar, imajlar, veri, alt alan adi (kurulum actiysa), Docker (kurulum kurduysa)
MEETINFO="$(python3 -c "import json
try:
    m=json.load(open('$MANIFEST'))
    d=next((str(x.get('preexisting')) for x in m.get('packages',[]) if x.get('name')=='docker-ce'),'none')
    vh=next((x['path'].split('/')[-2] for x in m.get('files_patched',[]) if x.get('marker')=='agfo-remote-meet'),'')
    print(d + '|' + m.get('child_domain','') + '|' + vh)
except Exception: print('none||')" 2>/dev/null)"
IFS='|' read -r DOCKPRE MEETCHILD MEETVH <<<"$MEETINFO"
if command -v docker >/dev/null && [ -f "$DIR/meet/docker-compose.yml" ]; then
  ( cd "$DIR/meet" && docker compose -p agfo-meet --env-file .env down -v --rmi all ) </dev/null >/dev/null 2>&1 || true
fi
if [ -n "$MEETVH" ] && [ -f "/usr/local/lsws/conf/vhosts/$MEETVH/vhost.conf" ]; then
  python3 - "/usr/local/lsws/conf/vhosts/$MEETVH/vhost.conf" <<'PY'
import os, re, sys
p = sys.argv[1]; t = open(p).read()
n = re.sub(r"\n?# agfo-remote-meet:start.*?# agfo-remote-meet:end\n?", "\n", t, flags=re.S)
st = os.stat(p); open(p + ".tmp", "w").write(n)
os.chmod(p + ".tmp", st.st_mode & 0o7777); os.chown(p + ".tmp", st.st_uid, st.st_gid); os.replace(p + ".tmp", p)
PY
  RELOAD_LSWS2=1
fi
if [ -n "$MEETCHILD" ] && command -v cyberpanel >/dev/null; then
  cyberpanel deleteChild --childDomain "$MEETCHILD" </dev/null >/dev/null 2>&1 || true
  RELOAD_LSWS2=1
fi
[ "${RELOAD_LSWS2:-0}" = 1 ] && { /usr/local/lsws/bin/lswsctrl restart >/dev/null 2>&1 || systemctl restart lsws; }
if command -v firewall-cmd >/dev/null && [ -n "$MEETVH$MEETCHILD" ]; then
  firewall-cmd -q --permanent --remove-port=10000/udp 2>/dev/null; firewall-cmd -q --remove-port=10000/udp 2>/dev/null
fi
if [ "$DOCKPRE" = "False" ] && command -v docker >/dev/null && [ -z "$(docker ps -aq 2>/dev/null)" ]; then
  systemctl disable --now docker docker.socket containerd >/dev/null 2>&1 || true
  DEBIAN_FRONTEND=noninteractive apt-get purge -y -qq docker-ce docker-ce-cli containerd.io docker-compose-plugin docker-buildx-plugin docker-ce-rootless-extras </dev/null >/dev/null 2>&1 || true
  rm -rf /var/lib/docker /var/lib/containerd
  rm -f /etc/apt/sources.list.d/agfo-docker.list /etc/apt/keyrings/agfo-docker.asc
fi
[ "${AGFO_KEEP_CONFIG:-0}" = 1 ] || rm -rf /var/lib/agfo-remote-meet

# servisler
systemctl stop agfo-remote-hub-later >/dev/null 2>&1 || true
systemctl disable --now agfo-remote-apply.path agfo-remote-certwatch.timer agfo-remote-hub agfo-remote-gate agfo-remote >/dev/null 2>&1 || true
rm -f /etc/systemd/system/agfo-remote-hub.service
rm -f /etc/systemd/system/agfo-remote-apply.path /etc/systemd/system/agfo-remote-apply.service
rm -f /etc/systemd/system/agfo-remote.service /etc/systemd/system/agfo-remote-gate.service /etc/systemd/system/agfo-remote-certwatch.service /etc/systemd/system/agfo-remote-certwatch.timer
systemctl daemon-reload

# port (manifestteki araclarla)
python3 - "$MANIFEST" <<'PY' | while read -r port via; do
import json, sys
try:
    for p in json.load(open(sys.argv[1])).get("ports", []):
        print(p.get("port"), p.get("via") or "")
except Exception:
    pass
PY
  case "$via" in
    firewalld) firewall-cmd -q --remove-port="$port/tcp" 2>/dev/null; firewall-cmd -q --permanent --remove-port="$port/tcp" 2>/dev/null ;;
    ufw) ufw delete allow "$port/tcp" >/dev/null 2>&1 ;;
  esac
done

# dosyalar
if [ "${AGFO_KEEP_CONFIG:-0}" = 1 ]; then
  find "$DIR" -mindepth 1 -maxdepth 1 ! -name config ! -name mc -exec rm -rf {} + 2>/dev/null
  find "$DIR/mc" -mindepth 1 -maxdepth 1 ! -name meshcentral-data ! -name meshcentral-backups -exec rm -rf {} + 2>/dev/null
  echo "[$SLUG] kaldirildi; ayarlar ve MeshCentral verisi $DIR altinda korundu"
else
  rm -rf "${DIR:?}"
  rm -f /root/agfo-remote-credentials.txt
  userdel agfo-remote >/dev/null 2>&1 || true
  getent group agfo-remote >/dev/null && groupdel agfo-remote >/dev/null 2>&1
fi
[ "${AGFO_PURGE_ARCHIVE:-0}" = 1 ] && rm -rf "/var/lib/agfo/packages/$SLUG"
systemctl restart --no-block lscpd 2>/dev/null || true
rm -f "$MANIFEST"

# iz denetimi
LEFT=""
for f in /etc/apt/sources.list.d/agfo-docker.list /etc/systemd/system/agfo-remote-matrix.service /etc/apt/sources.list.d/agfo-continuwuity.list /etc/systemd/system/agfo-remote-hub.service /etc/systemd/system/agfo-remote.service /etc/systemd/system/agfo-remote-gate.service /etc/systemd/system/agfo-remote-apply.path /etc/systemd/system/agfo-remote-certwatch.timer \
         /usr/local/CyberCP/baseTemplate/templatetags/agfo_remote_menu.py /var/lib/agfo/menu.d/$SLUG.json /var/lib/agfo/remote-menu; do
  [ -e "$f" ] && LEFT="$LEFT $f"
done
[ -f "$TPL" ] && grep -q "agfo-menu:$SLUG:" "$TPL" && LEFT="$LEFT $TPL(menu blogu)"
[ -f /etc/agfo/dc-extra-links.json ] && grep -q '"agfo-remote"' /etc/agfo/dc-extra-links.json && LEFT="$LEFT dc-extra-links(girdi)"
if [ "${AGFO_KEEP_CONFIG:-0}" != 1 ]; then
  [ -e "$DIR" ] && LEFT="$LEFT $DIR"
  [ -e /var/lib/agfo-remote-matrix ] && LEFT="$LEFT /var/lib/agfo-remote-matrix"
  [ -e /var/lib/agfo-remote-meet ] && LEFT="$LEFT /var/lib/agfo-remote-meet"
  [ -e /var/lib/agfo-remote-is ] && LEFT="$LEFT /var/lib/agfo-remote-is"
  id agfo-remote >/dev/null 2>&1 && LEFT="$LEFT kullanici:agfo-remote"
fi
if [ -n "$LEFT" ]; then echo "[$SLUG] kalan izler:$LEFT"; exit 1; fi
echo "[$SLUG] kaldirma tamam, iz yok"
