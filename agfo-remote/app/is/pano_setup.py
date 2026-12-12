#!/usr/bin/env python3
# AGFO Pano: Vikunja icinde "Pano" projesini ve "AGFO" ekibini hazirlar, kisi ekler.
#   pano_setup.py kur  <cfg-dizini> <vikunja-ic-adresi>
#   pano_setup.py kisi <cfg-dizini> <vikunja-ic-adresi> <kullanici> <e-posta> [ad soyad]
# Yonetici anahtari <cfg>/is-admin-token dosyasinda tutulur (yalniz root okur).
import json, os, secrets, subprocess, sys, urllib.error, urllib.request

PROJECT, TEAM = "Pano", "AGFO"


def req(base, method, path, body=None, tok=None):
    h = {"Content-Type": "application/json"}
    if tok:
        h["Authorization"] = "Bearer " + tok
    r = urllib.request.Request(base + "/api/v1" + path, method=method,
                               data=json.dumps(body).encode() if body is not None else None, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=20) as x:
            return x.status, json.loads(x.read().decode() or "null")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "null")
        except Exception:
            return e.code, None


def admin_token(cfg, base):
    p = os.path.join(cfg, "is-admin-token")
    if os.path.exists(p):
        t = open(p).read().strip()
        if req(base, "GET", "/user", tok=t)[0] == 200:
            return t
    creds = dict(l.split(": ", 1) for l in open(os.path.join(cfg, "is-admin.txt")).read().strip().splitlines() if ": " in l)
    s, b = req(base, "POST", "/login", {"username": creds["kullanici"], "password": creds["parola"], "long_token": False})
    if s != 200:
        raise SystemExit("yonetici girisi basarisiz (%s); parola degistiyse %s/is-admin.txt dosyasini guncelleyin" % (s, cfg))
    jwt = b["token"]
    s, routes = req(base, "GET", "/routes", tok=jwt)
    perm = {k: list(v.keys()) for k, v in routes.items()}
    s, b = req(base, "PUT", "/tokens", {"title": "AGFO Pano kurulum", "permissions": perm, "expires_at": "2099-01-01T00:00:00Z"}, jwt)
    if s not in (200, 201):
        raise SystemExit("yonetici anahtari olusturulamadi (%s %s)" % (s, b))
    old = os.umask(0o077)
    open(p, "w").write(b["token"])
    os.umask(old)
    return b["token"]


def ensure(cfg, base):
    t = admin_token(cfg, base)
    s, teams = req(base, "GET", "/teams?per_page=200", tok=t)
    team = next((x for x in teams or [] if x.get("name") == TEAM), None)
    if not team:
        s, team = req(base, "PUT", "/teams", {"name": TEAM, "description": "AGFO Pano"}, t)
    s, projects = req(base, "GET", "/projects?per_page=200", tok=t)
    proj = next((x for x in projects or [] if x.get("title") == PROJECT), None)
    if not proj:
        s, proj = req(base, "PUT", "/projects", {"title": PROJECT, "hex_color": "ff3d7f"}, t)
    s, shared = req(base, "GET", "/projects/%d/teams" % proj["id"], tok=t)
    if not any(x.get("id") == team["id"] for x in shared or []):
        req(base, "PUT", "/projects/%d/teams" % proj["id"], {"team_id": team["id"], "permission": 1}, t)
    info = {"project_id": proj["id"], "team_id": team["id"]}
    json.dump(info, open(os.path.join(cfg, "pano.json"), "w"))
    return t, info


def add_person(cfg, base, user, email, name):
    t, info = ensure(cfg, base)
    pw = secrets.token_urlsafe(9)
    r = subprocess.run(["docker", "exec", "agfo-is", "/app/vikunja/vikunja", "user", "create", "-u", user, "-e", email, "-p", pw],
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
    created = r.returncode == 0
    if not created and "exist" not in r.stdout.lower():
        raise SystemExit("hesap olusturulamadi: " + r.stdout.strip()[-200:])
    s, b = req(base, "PUT", "/teams/%d/members" % info["team_id"], {"username": user, "admin": False}, t)
    if s not in (200, 201) and not (s == 409 or (b and "already" in json.dumps(b).lower())):
        print("uyari: ekibe eklenemedi (%s %s)" % (s, b))
    if name:
        # ad soyad: kullanici kendi ayarlarindan da degistirebilir
        pass
    print("kullanici: %s" % user)
    print("parola: %s" % (pw if created else "(hesap zaten vardi, degismedi)"))


if __name__ == "__main__":
    if len(sys.argv) < 4:
        raise SystemExit(__doc__ or "kullanim: kur|kisi ...")
    cmd, cfg, base = sys.argv[1], sys.argv[2], sys.argv[3].rstrip("/")
    if cmd == "kur":
        _, info = ensure(cfg, base)
        print("pano hazir: proje %(project_id)s, ekip %(team_id)s" % info)
    elif cmd == "kisi" and len(sys.argv) >= 6:
        add_person(cfg, base, sys.argv[4], sys.argv[5], " ".join(sys.argv[6:]))
    else:
        raise SystemExit("kullanim: kur|kisi")
