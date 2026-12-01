#!/bin/bash
# AGFO Package Runner kaldirma: uygulama klasoru, settings/urls kayitlari, sudoers, manifest.
set -euo pipefail
APP="agfoPackageRunner"; SLUG="agfo-package-runner"
CP=/usr/local/CyberCP
[ "$(id -u)" = 0 ] || exit 1
cp -a "$CP/CyberCP/settings.py" "/root/settings.py.before-uninstall-$SLUG"
cp -a "$CP/CyberCP/urls.py" "/root/urls.py.before-uninstall-$SLUG"
python3 - "$APP" <<'PY'
import sys, re
app = sys.argv[1]
s = "/usr/local/CyberCP/CyberCP/settings.py"
t = open(s).read()
t = re.sub(r'\n# [A-Z_]+_BEGIN\nINSTALLED_APPS = list\(INSTALLED_APPS\) \+ \["%s"\]\n(# [A-Z_]+_END\n)?' % app, "\n", t)
t = "\n".join(l for l in t.split("\n") if '["%s"]' % app not in l and l.strip() not in ("'%s'," % app, '"%s",' % app))
open(s, "w").write(t)
u = "/usr/local/CyberCP/CyberCP/urls.py"
lines = open(u).read().split("\n")
keep = [l for l in lines if '"%s.urls"' % app not in l and "'%s.urls'" % app not in l]
open(u, "w").write("\n".join(keep))
PY
rm -rf "${CP:?}/${APP:?}"
rm -f "/var/lib/agfo/installed/$SLUG.json"
systemctl restart lscpd
echo "kaldirildi: $SLUG (is verisi /var/lib altinda birakildi)"
