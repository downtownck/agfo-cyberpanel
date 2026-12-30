#!/usr/bin/env bash
# AGFO Kayitlar ekranini AGFO Panel'e ekler ya da kaldirir.  panel.sh add KOK CONFIG KAYNAK | panel.sh del KOK
set -euo pipefail
DO="$1"; ROOT="$2"
PHP="${AGFO_PANEL_PHP:-/usr/local/lsws/lsphp84/bin/php}"
OWNER="$(stat -c %U "$ROOT")"; GROUP="$(stat -c %G "$ROOT")"
FILES="app/Filament/Pages/Kayitlar.php app/Http/Controllers/KayitlarController.php app/Console/Commands/KayitlarBaglan.php resources/views/filament/pages/kayitlar.blade.php public/css/agfo/kayitlar.css public/js/agfo/kayitlar.js public/js/agfo/kayitlar-ekran.js"
[ "$OWNER" != root ] || { echo "panel klasoru root sahipli"; exit 1; }
[ -x "$PHP" ] || { echo "PHP yok: $PHP"; exit 1; }
artisan() { ( cd "$ROOT" && runuser -u "$OWNER" -- "$PHP" artisan "$@" ); }
fresh() { artisan optimize:clear >/dev/null && artisan optimize >/dev/null; }
drop() { for f in $FILES; do rm -f "$ROOT/$f"; done; }
# Hazir ekranlar listesi (AGFO_READY) doluysa yeni sayfa da listeye girer; Domain Center baglantisi panelde ikinci kez gorunmez.
mark() {
  python3 - "$1" "$ROOT" <<'PY'
import os, re, sys
do, root = sys.argv[1:]
def put(path, new, old):
    if new == old:
        return
    st = os.stat(path)
    with os.fdopen(os.open(path + ".agfo-tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
        f.write(new)
    os.chmod(path + ".agfo-tmp", st.st_mode & 0o7777)
    os.chown(path + ".agfo-tmp", st.st_uid, st.st_gid)
    os.replace(path + ".agfo-tmp", path)
env = os.path.join(root, ".env")
if os.path.isfile(env):
    old = open(env, encoding="utf-8").read()
    def line(m):
        items = [x for x in m.group(2).split(",") if x.strip() and x.strip() != "/admin/kayitlar"]
        return m.group(1) + ",".join(items + (["/admin/kayitlar"] if do == "add" and items else [])) + m.group(3)
    put(env, re.sub(r'(?m)^(AGFO_READY="?)([^"\n]*)("?)$', line, old), old)
dc = os.path.join(root, "app/Support/Dc.php")
if os.path.isfile(dc):
    old = open(dc, encoding="utf-8").read()
    a, b = "HIDE = ['AGFO Panel'];", "HIDE = ['AGFO Panel', 'Kay\u0131tlar'];"
    put(dc, old.replace(a, b) if do == "add" else old.replace(b, a), old)
PY
}
if [ "$DO" = del ]; then drop; mark del; fresh; exit 0; fi
CONF="$3"; SRC="$4"
for f in $FILES; do
  d="$(dirname "$ROOT/$f")"; [ -d "$d" ] || install -d -m 0755 -o "$OWNER" -g "$GROUP" "$d"
  install -m 0644 -o "$OWNER" -g "$GROUP" "$SRC/$f" "$ROOT/$f"
done
mark add
if artisan optimize:clear >/dev/null && python3 -c "import json,sys;c=json.load(open(sys.argv[1]));print(json.dumps({'port':c['port'],'key':c['panel_key']}))" "$CONF" | artisan agfo:kayitlar >/dev/null \
  && artisan optimize >/dev/null && artisan route:list --path=admin/kayitlar 2>/dev/null | grep -q 'kayitlar/veri'; then exit 0; fi
echo "panel ekrani geri aliniyor"
drop; mark del; fresh || true
exit 1
