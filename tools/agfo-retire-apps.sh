#!/bin/bash
# Retire old CyberPanel-embedded AGFO apps: everything is moved to /root/agfo-retired/<ts>/, nothing deleted.
# Usage: retire.sh "<apps>" "<helpers>" "<units>"
set -euo pipefail
APPS="$1"; HELPERS="${2:-}"; UNITS="${3:-}"
CP=/usr/local/CyberCP
TS="$(date +%Y%m%d-%H%M%S)"
R="/root/agfo-retired/$TS"
mkdir -p "$R/apps" "$R/sbin" "$R/sudoers" "$R/units"
cp -a "$CP/CyberCP/settings.py" "$R/settings.py"
cp -a "$CP/CyberCP/urls.py" "$R/urls.py"

restore() {
  echo "!! geri aliniyor"
  for a in $APPS; do [ -d "$R/apps/$a" ] && [ ! -d "$CP/$a" ] && mv "$R/apps/$a" "$CP/$a"; done
  for h in "$R"/sbin/*; do [ -f "$h" ] && mv "$h" /usr/local/sbin/; done
  for s in "$R"/sudoers/*; do [ -f "$s" ] && mv "$s" /etc/sudoers.d/; done
  cp -a "$R/settings.py" "$CP/CyberCP/settings.py"
  cp -a "$R/urls.py" "$CP/CyberCP/urls.py"
  for u in $UNITS; do systemctl enable --now "$u" >/dev/null 2>&1 || true; done
  systemctl restart lscpd
}

python3 - "$APPS" <<'PY'
import sys, re
apps = sys.argv[1].split()
def keep(line):
    for a in apps:
        if re.search(r"""['"]%s(\.urls)?['"]""" % re.escape(a), line):
            return False
    return True
for f in ("/usr/local/CyberCP/CyberCP/settings.py", "/usr/local/CyberCP/CyberCP/urls.py"):
    lines = open(f).read().split("\n")
    open(f, "w").write("\n".join(l for l in lines if keep(l)))
PY

for a in $APPS; do [ -d "$CP/$a" ] && mv "$CP/$a" "$R/apps/$a"; done
for h in $HELPERS; do
  [ -f "/usr/local/sbin/$h" ] && mv "/usr/local/sbin/$h" "$R/sbin/"
  for s in $(grep -l "/usr/local/sbin/$h" /etc/sudoers.d/* 2>/dev/null || true); do mv "$s" "$R/sudoers/"; done
done
visudo -c >/dev/null || { echo "sudoers bozuk"; restore; exit 1; }
for u in $UNITS; do
  systemctl disable --now "$u" >/dev/null 2>&1 || true
  [ -f "/etc/systemd/system/$u" ] && cp -a "/etc/systemd/system/$u" "$R/units/"
done

systemctl restart lscpd
sleep 7
root=$(curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1:8090/ || echo 000)
ws=$(curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1:8090/websites/listWebsites || echo 000)
pr=$(curl -sk -o /dev/null -w '%{http_code}' https://127.0.0.1:8090/package-runner/ || echo 000)
echo "saglik: / $root websites $ws runner $pr"
if [ "$root" != 200 ] || [ "$ws" != 302 ] || [ "$pr" != 302 ]; then restore; exit 1; fi
echo "emekliye ayrildi -> $R"
