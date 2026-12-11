#!/bin/bash
# AGFO Remote Ayarlar ekranindan gelen degisiklikleri uygular (root, systemd path birimi tetikler).
set -uo pipefail
DIR=/opt/agfo-remote
CFG="$DIR/config/config.json"
GATE="$DIR/gate"
PENDING="$GATE/pending.json"
STATUS="$GATE/status.json"
MC="$DIR/mc"
[ -f "$PENDING" ] || exit 0
status() { python3 - "$STATUS" "$1" "$2" <<'PY'
import json, os, sys, time, pwd
p, ok, msg = sys.argv[1:4]
json.dump({"ok": ok == "1", "message": msg, "time": time.strftime("%Y-%m-%d %H:%M:%S")}, open(p + ".tmp", "w"))
u = pwd.getpwnam("agfo-remote"); os.chown(p + ".tmp", u.pw_uid, u.pw_gid); os.chmod(p + ".tmp", 0o600)
os.replace(p + ".tmp", p)
PY
}
mv -f "$PENDING" "$GATE/applying.json"
ERR="$(python3 - "$CFG" "$GATE/applying.json" 2>&1 >/dev/null <<'PY'
import json, os, re, sys
cp, pp = sys.argv[1:3]
c = json.load(open(cp)); p = json.load(open(pp))
sec = c.setdefault("security", {})
if p.get("mode") in ("off", "email", "app"):
    sec["mode"] = p["mode"]
try:
    sec["remember_days"] = max(0, min(30, int(p.get("remember_days", sec.get("remember_days", 1)))))
except (TypeError, ValueError):
    pass
em = (p.get("email") or "").strip()
if em:
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", em):
        sys.exit("gecersiz e-posta")
    c["admin_email"] = em.lower()
if sec.get("mode") == "email" and not c.get("admin_email"):
    sys.exit("e-posta adresi gerekli")
s = c.setdefault("smtp", {})
for k in ("host", "port", "user", "from", "tls"):
    if k in p.get("smtp", {}):
        s[k] = str(p["smtp"][k]).strip()
if p.get("smtp", {}).get("pass") is not None:
    s["pass"] = p["smtp"]["pass"]
if sec.get("mode") == "email" and not s.get("host"):
    sys.exit("e-posta kodu icin SMTP sunucusu gerekli")
fd = os.open(cp + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, "w") as f:
    json.dump(c, f, indent=2, ensure_ascii=False)
os.replace(cp + ".tmp", cp)
PY
)" || { status 0 "Kaydedilemedi: ${ERR##*$'\n'}"; rm -f "$GATE/applying.json"; exit 1; }
rm -f "$GATE/applying.json"
read -r HOST PORT CERT KEY GPORT MODE EMAIL GUSER < <(python3 -c "
import json;c=json.load(open('$CFG'))
print(c['host'],c['port'],c['tls']['cert'],c['tls']['key'],c['gate']['port'],c['security']['mode'],c.get('admin_email') or '-',c['gate']['user'])")
python3 "$DIR/app/mkconfig.py" "$CFG" "$MC/meshcentral-data/config.json" "$HOST" "$PORT" "$CERT" "$KEY" "$GATE/gate.json" "$GPORT" >/dev/null || { status 0 "Yapilandirma yazilamadi"; exit 1; }
chown agfo-remote:agfo-remote "$MC/meshcentral-data/config.json" "$GATE/gate.json"
systemctl stop agfo-remote
OUT="$(cd "$MC" && runuser -u agfo-remote -- env HOME="$MC" PATH="$DIR/node/bin:/usr/bin:/bin" "$DIR/node/bin/node" "$DIR/app/setuser.js" "$MC" "$GUSER" "$EMAIL" "$MODE" 2>&1)"
RC=$?
systemctl start agfo-remote
systemctl restart agfo-remote-gate
if [ $RC -ne 0 ]; then status 0 "Hesap ayarlanamadi: $OUT"; exit 1; fi
status 1 "Uygulandi"
