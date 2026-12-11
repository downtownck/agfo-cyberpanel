#!/usr/bin/env python3
"""AGFO Remote: Continuwuity ilk kullanicisini (sunucu yoneticisi "agfo") olusturur.

Continuwuity ilk acilista kayitlara tek seferlik bir ilk kullanici anahtari yazar; ilk hesap acilmadan
ayardaki registration_token calismaz. Bu betik anahtari journal'dan okur, yonetici hesabini acar ve
bilgilerini 0600 dosyaya yazar. Hesap zaten varsa hicbir sey yapmaz. Python 3.8 uyumlu, yalnizca stdlib.
Kullanim: mxadmin.py <port> <cikti.json>
"""
import json
import os
import re
import secrets
import subprocess
import sys
import urllib.error
import urllib.request


def post(port, body):
    req = urllib.request.Request("http://127.0.0.1:%s/_matrix/client/v3/register" % port,
                                 data=json.dumps(body).encode(), headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return r.status, json.loads(r.read().decode() or "{}")
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}


def main():
    port, out = sys.argv[1], sys.argv[2]
    if os.path.exists(out):
        print("yonetici hesabi zaten var")
        return 0
    log = subprocess.run(["journalctl", "-u", "agfo-remote-matrix", "-o", "cat", "--no-pager"],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, universal_newlines=True).stdout
    log = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", log)  # renk kodlari
    toks = re.findall(r"using the registration token ([A-Za-z0-9]{8,})", log)
    if not toks:
        print("ilk kullanici anahtari journal'da bulunamadi")
        return 2
    first = toks[-1]
    user, pw = "agfo", secrets.token_urlsafe(24)
    base = {"username": user, "password": pw, "inhibit_login": True}
    code, j = post(port, base)
    for _ in range(4):
        if code != 401 or not j.get("session"):
            break
        done = j.get("completed") or []
        flows = [f.get("stages") or [] for f in j.get("flows") or []]
        flow = next((f for f in flows if all(s in ("m.login.registration_token", "m.login.dummy") for s in f)), flows[0] if flows else [])
        nxt = next((s for s in flow if s not in done), None)
        if not nxt:
            break
        auth = {"type": nxt, "session": j["session"]}
        if nxt == "m.login.registration_token":
            auth["token"] = first
        code, j = post(port, dict(base, auth=auth))
    if code != 200:
        print("yonetici hesabi acilamadi: %s %s %s" % (code, j.get("errcode", ""), j.get("error", "")))
        return 3
    fd = os.open(out + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        json.dump({"user_id": j.get("user_id"), "password": pw}, f)
    os.replace(out + ".tmp", out)
    print("yonetici hesabi acildi: %s" % j.get("user_id"))
    return 0


if __name__ == "__main__":
    sys.exit(main())
