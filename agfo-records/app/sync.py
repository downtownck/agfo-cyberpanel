#!/usr/bin/env python3
"""Finds the sites with AGFO Native Forms on the servers and connects them (run as root).

  sync.py            connect new sites, keep the numbers of known ones
  sync.py list       connected sites, without keys
  sync.py off        turn the connection off on every site
"""
import grp
import json
import os
import re
import shlex
import subprocess
import sys
from urllib.parse import urlsplit

STATE = os.environ.get("AGFO_REC_STATE", "/var/lib/agfo-records")
PATH = os.path.join(STATE, "keys", "sites.json")
SERVERS = "/var/lib/agfo/deploy-center/config.json"

# Runs on each server. Prints one JSON line; the key travels over the existing SSH connection only.
WORKER = r'''
import glob, json, os, pwd, re, subprocess, sys
MODE = "@MODE@"
P = "agfo-native-intake-forms"
php = next((p for p in ["/usr/local/lsws/lsphp%s/bin/php" % v for v in ("83", "82", "84")] if os.path.isfile(p)), None)
out = {"sites": [], "skipped": []}
roots = sorted(set(x.split("/wp-content/")[0] for g in ("/home/*/*", "/home/*/*/*") for x in glob.glob(g + "/wp-content/plugins/%s/%s.php" % (P, P))))
def wp(user, root, *args):
    r = subprocess.run(["sudo", "-n", "-u", user, php, "/usr/bin/wp", "--path=" + root, "--skip-themes"] + list(args), stdout=subprocess.PIPE, stderr=subprocess.PIPE, stdin=subprocess.DEVNULL, timeout=90)
    return r.returncode, r.stdout.decode("utf-8", "replace").strip().splitlines()
for root in roots:
    name = root[6:]
    try:
        head = open("%s/wp-content/plugins/%s/%s.php" % (root, P, P), encoding="utf-8", errors="replace").read(4000)
        m = re.search(r"Version:\s*(\d+)\.(\d+)", head)
        user = pwd.getpwuid(os.stat(root).st_uid).pw_name
        if user in ("root", "nobody"):
            user = pwd.getpwuid(os.stat(root + "/wp-config.php").st_uid).pw_name
        if user == "root" or not php or not os.path.isfile("/usr/bin/wp"):
            out["skipped"].append([name, "wp-cli calistirilamadi"]); continue
        if not m or (int(m.group(1)), int(m.group(2))) < (6, 5):
            out["skipped"].append([name, "eklenti eski"]); continue
        code, lines = wp(user, root, "option", "get", "home")
        home = lines[-1] if code == 0 and lines else ""
        # Some sites still store http:// although they are served over https; requests always go over https.
        home = re.sub(r"^http://", "https://", home)
        if not re.match(r"^https://[A-Za-z0-9.-]+(/|$)", home):
            out["skipped"].append([name, "site adresi okunamadi"]); continue
        code, lines = wp(user, root, "agfo-nif", "remote", MODE)
        key = lines[-1] if lines else ""
        if MODE == "on" and not re.match(r"^[a-f0-9]{64}$", key):
            out["skipped"].append([name, "eklenti kapali"]); continue
        out["sites"].append({"url": home, "key": key if MODE == "on" else ""})
    except Exception as e:
        out["skipped"].append([name, type(e).__name__])
print("AGFO-RESULT " + json.dumps(out))
'''


def servers():
    try:
        with open(SERVERS, encoding="utf-8") as f:
            found = json.load(f).get("servers") or {}
    except (OSError, ValueError):
        found = {}
    return found or {"netcup": {"kind": "local"}}


def run(server, mode):
    command = ["python3", "-"]
    if server.get("kind") == "ssh":
        with open(server["cmd_file"], encoding="utf-8") as f:
            command = shlex.split(f.read().strip()) + ["python3 -"]
    r = subprocess.run(command, input=WORKER.replace("@MODE@", mode).encode(), stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=1500)
    for line in reversed(r.stdout.decode("utf-8", "replace").splitlines()):
        if line.startswith("AGFO-RESULT "):
            return json.loads(line[12:])
    raise RuntimeError(r.stderr.decode("utf-8", "replace").strip()[-200:] or "yanit yok")


def load():
    try:
        with open(PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"next": 1, "sites": []}


def save(book):
    fd = os.open(PATH + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o640)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(book, f, indent=1)
    os.chmod(PATH + ".tmp", 0o640)
    try:
        os.chown(PATH + ".tmp", 0, grp.getgrnam("agfo-records").gr_gid)
    except KeyError:
        pass
    os.replace(PATH + ".tmp", PATH)


def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else "on"
    book = load()
    if mode == "list":
        for s in sorted(book["sites"], key=lambda s: s["site"]):
            print("%-22s %s" % (s["site"], s["server"]))
        return 0
    if mode not in ("on", "off"):
        print(__doc__)
        return 2
    failed = 0
    for name, server in sorted(servers().items()):
        try:
            result = run(server, mode)
        except Exception as e:  # the other server is still connected
            print("%s: okunamadi (%s)" % (name, str(e)[:160]))
            failed += 1
            continue
        found = {}
        for s in result["sites"]:
            host = re.sub(r"^www\.", "", urlsplit(s["url"]).hostname or "")
            if host:
                found[host] = s
        if mode == "on":
            old = {s["site"]: s for s in book["sites"]}
            for host, s in found.items():
                if host in old:
                    old[host].update(url=s["url"], key=s["key"], server=name)
                else:
                    number = book.setdefault("numbers", {}).get(host) or book["next"]
                    if number == book["next"]:
                        book["next"] += 1
                    book["numbers"][host] = number  # a number is never given to another site
                    book["sites"].append({"n": number, "site": host, "url": s["url"], "key": s["key"], "server": name})
            # A site that was removed or switched off is dropped; its number stays reserved.
            book["sites"] = [s for s in book["sites"] if s["server"] != name or s["site"] in found]
        else:
            book["sites"] = [s for s in book["sites"] if s["server"] != name]
        print("%s: %d site %s" % (name, len(found), "bagli" if mode == "on" else "kapatildi"))
        for site, why in result["skipped"]:
            print("  atlandi: %s (%s)" % (site, why))
    save(book)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
