#!/bin/bash
# AGFO Package Runner — CyberPanel ici uygulama (agfoPackageRunner). Iki sunucuda ayni kod.
set -euo pipefail
APP_VERSION="3.1.2"
SLUG="agfo-package-runner"
APP="agfoPackageRunner"
URL_PREFIX="package-runner/"
MARK="AGFO_RUNNER"
SUDOERS_NAME="agfo-package-runner"
HERE="$(cd "$(dirname "$0")" && pwd)"
CP=/usr/local/CyberCP
TS="$(date +%Y%m%d-%H%M%S)"
BK="/root/agfo-install-backup-${APP:?}-${TS}"
[ "$(id -u)" = 0 ] || { echo "root gerekli"; exit 1; }
[ -d "$CP" ] || { echo "CyberPanel yok"; exit 1; }
umask 022

echo "== ${SLUG:?} ${APP_VERSION:?}"
mkdir -p "$BK"
[ -d "$CP/$APP" ] && cp -a "$CP/$APP" "$BK/app"
mkdir -p "$BK/sbin"
for f in "$HERE"/sbin/*; do
  [ -f "$f" ] || continue
  b=$(basename "$f")
  [ -f "/usr/local/sbin/$b" ] && cp -a "/usr/local/sbin/$b" "$BK/sbin/$b"
done
cp -a "$CP/CyberCP/settings.py" "$BK/settings.py"
cp -a "$CP/CyberCP/urls.py" "$BK/urls.py"

rollback() {
  echo "!! geri aliniyor"
  rm -rf "${CP:?}/${APP:?}"
  [ -d "$BK/app" ] && cp -a "$BK/app" "$CP/$APP"
  for f in "$BK"/sbin/*; do [ -f "$f" ] && cp -a "$f" "/usr/local/sbin/$(basename "$f")"; done
  cp -a "$BK/settings.py" "$CP/CyberCP/settings.py"
  cp -a "$BK/urls.py" "$CP/CyberCP/urls.py"
  systemctl restart lscpd || true
}

# Uygulama dosyalari (is verisi /var/lib altinda, dokunulmaz)
rm -rf "${CP:?}/${APP:?}.new"
cp -a "$HERE/app/$APP" "$CP/$APP.new"
rm -rf "${CP:?}/${APP:?}"
mv "$CP/$APP.new" "$CP/$APP"
echo "$APP_VERSION" > "$CP/$APP/VERSION"
chown -R root:root "$CP/$APP"
find "$CP/$APP" -type d -exec chmod 755 {} +
find "$CP/$APP" -type f -exec chmod 644 {} +
for f in "$HERE"/sbin/*; do
  [ -f "$f" ] && install -m 755 -o root -g root "$f" "/usr/local/sbin/$(basename "$f")"
done
if [ -f "$HERE/sudoers" ]; then
  install -m 440 "$HERE/sudoers" "/etc/sudoers.d/.${SUDOERS_NAME:?}.tmp"
  if visudo -cf "/etc/sudoers.d/.$SUDOERS_NAME.tmp" >/dev/null; then
    mv "/etc/sudoers.d/.$SUDOERS_NAME.tmp" "/etc/sudoers.d/$SUDOERS_NAME"
  else
    rm -f "/etc/sudoers.d/.$SUDOERS_NAME.tmp"; echo "sudoers gecersiz, eskisi korundu"
  fi
fi

# settings / urls kayitlari (yoksa ekle)
grep -qE "[\"']$APP[\"']" "$CP/CyberCP/settings.py" || \
  printf '\n# %s_BEGIN\nINSTALLED_APPS = list(INSTALLED_APPS) + ["%s"]\n# %s_END\n' "$MARK" "$APP" "$MARK" >> "$CP/CyberCP/settings.py"
grep -qE "[\"']$APP\.urls[\"']" "$CP/CyberCP/urls.py" || \
  printf '\nfrom django.urls import path as _p_%s, include as _i_%s\nurlpatterns.insert(0, _p_%s("%s", _i_%s("%s.urls")))\n' \
    "$APP" "$APP" "$APP" "$URL_PREFIX" "$APP" "$APP" >> "$CP/CyberCP/urls.py"

systemctl restart lscpd
sleep 6
code=$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:8090/$URL_PREFIX" || echo 000)
root=$(curl -sk -o /dev/null -w '%{http_code}' "https://127.0.0.1:8090/" || echo 000)
echo "saglik: / $root, /$URL_PREFIX $code"
if [ "$root" != 200 ] || { [ "$code" != 302 ] && [ "$code" != 200 ]; }; then rollback; exit 1; fi

# Manifest + sunucu arsivi
mkdir -p /var/lib/agfo/installed "/var/lib/agfo/packages/$SLUG"
python3 - "$SLUG" "$APP_VERSION" "$APP" <<'PY'
import json, sys, datetime
slug, ver, app = sys.argv[1:4]
m = {"slug": slug, "version": ver, "kind": "cyberpanel-app",
     "installed_at": datetime.datetime.now().isoformat(timespec="seconds"),
     "paths": ["/usr/local/CyberCP/" + app], "units": [], "ports": [],
     "files_patched": [{"path": "/usr/local/CyberCP/CyberCP/settings.py", "marker": app},
                       {"path": "/usr/local/CyberCP/CyberCP/urls.py", "marker": app + ".urls"}]}
json.dump(m, open("/var/lib/agfo/installed/%s.json" % slug, "w"), indent=1)
PY
if [ -n "${AGFO_PKG_ZIP:-}" ] && [ -f "$AGFO_PKG_ZIP" ]; then cp -f "$AGFO_PKG_ZIP" "/var/lib/agfo/packages/$SLUG/"; fi
echo "tamam: $SLUG $APP_VERSION (yedek $BK)"
