#!/bin/bash
# AGFO DNS onarim: agfo-dns 1.4.0/1.4.1 kurulumunun ezdigi Domain Center ayarlarini
# (config/settings.php) ve dosya sahipliklerini son agfo-dc-update yedeginden geri yukler.
set -euo pipefail
DST=/opt/agfo-dns/poweradmin
CUR="$DST/config/settings.php"
TS="$(date +%Y%m%d-%H%M%S)"
say() { echo "[agfo-dns-onarim] $*"; }
die() { echo "[agfo-dns-onarim] HATA: $*" >&2; exit 1; }
[ "$(id -u)" = 0 ] || die "root gerekli"
[ -d "$DST" ] || die "$DST yok"

B=""
for d in $(ls -1dt /root/agfo-retired/domain-center-*/poweradmin 2>/dev/null); do
  if grep -q "'modules'" "$d/config/settings.php" 2>/dev/null; then B="$d"; break; fi
done
[ -n "$B" ] || { ls -1d /root/agfo-retired/* 2>/dev/null; die "Domain Center ayarli yedek bulunamadi"; }
say "yedek: $B"

[ -f "$CUR" ] && cp -a "$CUR" "/root/agfo-dns-settings-ezilen-$TS.php"
cp -a "$B/config/settings.php" "$CUR"
say "settings.php geri yuklendi (ezilen dosya: /root/agfo-dns-settings-ezilen-$TS.php)"

python3 - "$DST" "$B" <<'PY'
import os, stat, sys
dst, ref = sys.argv[1], sys.argv[2]
n = 0
for root, dirs, files in os.walk(dst):
    for name in [""] + dirs + files:
        p = os.path.join(root, name) if name else root
        r = os.path.join(ref, os.path.relpath(p, dst))
        try:
            st = os.lstat(r)
        except OSError:
            continue
        if stat.S_ISLNK(st.st_mode):
            continue
        os.lchown(p, st.st_uid, st.st_gid)
        os.chmod(p, stat.S_IMODE(st.st_mode))
        n += 1
print("[agfo-dns-onarim] sahiplik/izin geri yuklendi: %d oge" % n)
PY
# yeni eklenen ve yedekte olmayan dosyalar: index.php sahibine
O="$(stat -c %U:%G "$B/index.php")"
find "$DST" -newer "$B/index.php" ! -path "$CUR" -exec chown -h "$O" {} + 2>/dev/null || true
if [ -d "$B/var" ]; then mkdir -p "$DST/var/cache"; chown -R "$(stat -c %U:%G "$B/var")" "$DST/var"; fi
rm -rf "$DST/var/cache"/* 2>/dev/null || true

systemctl restart agfo-dns-php; sleep 2; systemctl restart agfo-dns; sleep 2
t=$(python3 -c "import json;print(json.load(open('/opt/agfo-dns/config/config.json'))['auth']['login_token'])")
j=$(mktemp); curl -sk -c "$j" -b "$j" -L -o /dev/null "https://127.0.0.1:8827/?t=$t" -H 'Host: agfocert.net' || true
code=$(curl -sk -c "$j" -b "$j" -o /dev/null -w '%{http_code}' https://127.0.0.1:8827/agfo/sites -H 'Host: agfocert.net' || echo 000)
rm -f "$j"
say "Domain Center /agfo/sites: HTTP $code"
[ "$code" = 200 ] || die "saglik denetimi basarisiz; journalctl -u agfo-dns-php -n 50"
say "tamam"
