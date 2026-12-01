#!/usr/bin/env python3
"""AGFO Deploy Center agent: runs as root on each server (Netcup locally, Hetzner over SSH).

Reads one JSON request on argv[1] (base64) and, for some actions, a tar.gz on stdin.
Prints one JSON line. Python 3.8+ standard library only.

Actions:
  scan                         sites + plugins (version, content hash)
  pack    {site, slug}         plugin dir as tar.gz on stdout (base64 framed)
  deploy  {site, slug, version, expect_hash?}  stdin = tar.gz with top folder <slug>
  rollback {site, slug, backup?}
  backups {site, slug}
"""
import base64
import hashlib
import io
import json
import os
import pwd
import re
import shutil
import socket
import ssl
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.error
import urllib.request

AGENT_VERSION = "1.0.0"
STATE = "/var/lib/agfo/deploy-center-agent"
BACKUPS = os.path.join(STATE, "backups")
SG_SOCK = "/run/agfo-safeguard-console.sock"
SG_TOKEN = "/etc/agfo-safeguard-console/client.token"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
DOMAIN_RE = re.compile(r"^[a-z0-9.-]{3,253}$")
HEADER_KEYS = {"Plugin Name": "name", "Version": "version", "Text Domain": "text_domain"}
KEEP_BACKUPS = 5
FATAL_MARKERS = ("There has been a critical error", "Sitenizde ciddi bir sorun", "Fatal error</b>")


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


# ---------------------------------------------------------------- SafeGuard
def safeguard(action, payload=None):
    try:
        token = open(SG_TOKEN, encoding="utf-8").read().strip()
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(120)
        s.connect(SG_SOCK)
        raw = json.dumps({"token": token, "action": action, "payload": payload or {}}).encode()
        s.sendall(struct.pack("!I", len(raw)) + raw)
        head = b""
        while len(head) < 4:
            chunk = s.recv(4 - len(head))
            if not chunk:
                raise ConnectionError("closed")
            head += chunk
        n = struct.unpack("!I", head)[0]
        body = b""
        while len(body) < n:
            chunk = s.recv(min(65536, n - len(body)))
            if not chunk:
                raise ConnectionError("closed")
            body += chunk
        s.close()
        return json.loads(body.decode("utf-8"))
    except Exception as exc:  # SafeGuard is optional on a server
        return {"ok": False, "error": "safeguard: %s" % type(exc).__name__}


# -------------------------------------------------------------------- sites
def discover_sites():
    sites = {}
    reg = safeguard("sites")
    for s in reg.get("sites", []) if reg.get("ok") else []:
        d = str(s.get("domain", "")).lower()
        root = "/home/%s/public_html" % d
        if DOMAIN_RE.match(d) and os.path.isfile(os.path.join(root, "wp-config.php")):
            sites[d] = {"root": root, "user": s.get("user") or "", "source": "safeguard"}
    try:
        homes = sorted(os.listdir("/home"))
    except OSError:
        homes = []
    for d in homes:
        root = "/home/%s/public_html" % d
        if d not in sites and DOMAIN_RE.match(d) and os.path.isfile(os.path.join(root, "wp-config.php")):
            sites[d] = {"root": root, "user": "", "source": "filesystem"}
    for d, s in sites.items():
        if not s["user"]:
            try:
                s["user"] = pwd.getpwuid(os.stat(s["root"]).st_uid).pw_name
            except (KeyError, OSError):
                s["user"] = ""
    return sites


def site_of(domain):
    domain = str(domain or "").lower()
    if not DOMAIN_RE.match(domain):
        raise ValueError("invalid site")
    s = discover_sites().get(domain)
    if not s:
        raise ValueError("unknown site: %s" % domain)
    return domain, s


def read_header(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read(8192)
    except OSError:
        return {}
    res = {}
    for key, name in HEADER_KEYS.items():
        m = re.search(r"^[ \t/*#@]*" + re.escape(key) + r":[ \t]*(.+)$", text, re.M | re.I)
        if m:
            res[name] = m.group(1).strip().rstrip("*/").strip()[:200]
    return res


def plugin_main(pdir):
    best = None
    try:
        names = sorted(n for n in os.listdir(pdir) if n.endswith(".php"))
    except OSError:
        return None, {}
    slug = os.path.basename(pdir)
    for n in [slug + ".php"] + names:
        p = os.path.join(pdir, n)
        if os.path.isfile(p):
            h = read_header(p)
            if h.get("name"):
                return n, h
    return best, {}


def tree_hash(path):
    """Content hash: sorted relative paths + file bytes. Ignores mtimes and caches."""
    h = hashlib.sha256()
    files = 0
    for dp, dirs, names in os.walk(path, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in (".git", ".svn", "node_modules", "__pycache__"))
        for n in sorted(names):
            fp = os.path.join(dp, n)
            if os.path.islink(fp) or not os.path.isfile(fp):
                continue
            rel = os.path.relpath(fp, path).replace(os.sep, "/")
            h.update(rel.encode("utf-8", "surrogateescape") + b"\0")
            try:
                with open(fp, "rb") as fh:
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        h.update(chunk)
            except OSError:
                continue
            h.update(b"\0")
            files += 1
    return h.hexdigest(), files


def act_scan(req):
    res = {}
    for d, s in discover_sites().items():
        pdir = os.path.join(s["root"], "wp-content", "plugins")
        plugins = {}
        try:
            entries = sorted(os.listdir(pdir))
        except OSError:
            entries = []
        for slug in entries:
            p = os.path.join(pdir, slug)
            if not os.path.isdir(p) or os.path.islink(p) or not SLUG_RE.match(slug):
                continue
            main, h = plugin_main(p)
            if not main:
                continue
            digest, files = tree_hash(p)
            plugins[slug] = {"name": h.get("name", slug), "version": h.get("version", ""), "main": main,
                             "hash": digest, "files": files}
        res[d] = {"root": s["root"], "user": s["user"], "source": s["source"], "plugins": plugins}
    return {"ok": True, "agent": AGENT_VERSION, "host": socket.gethostname(), "sites": res}


def act_pack(req):
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    p = os.path.join(s["root"], "wp-content", "plugins", slug)
    if not os.path.isdir(p):
        raise ValueError("plugin not on site")
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        tf.add(p, arcname=slug, filter=lambda ti: None if ti.issym() or ti.islnk() else ti)
    digest, files = tree_hash(p)
    return {"ok": True, "hash": digest, "files": files, "tar_b64": base64.b64encode(buf.getvalue()).decode()}


# ------------------------------------------------------------------- deploy
def safe_extract(data, dest, slug):
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
        members = tf.getmembers()
        for m in members:
            name = m.name
            if name.startswith("/") or ".." in name.split("/") or not (name == slug or name.startswith(slug + "/")):
                raise ValueError("unsafe archive member: %s" % name[:120])
            if not (m.isfile() or m.isdir()):
                raise ValueError("unsupported archive member: %s" % name[:120])
        tf.extractall(dest, members=members)


def chown_tree(path, user):
    pw = pwd.getpwnam(user)
    for dp, dirs, names in os.walk(path):
        os.chown(dp, pw.pw_uid, pw.pw_gid)
        os.chmod(dp, 0o755)
        for n in names:
            fp = os.path.join(dp, n)
            os.chown(fp, pw.pw_uid, pw.pw_gid)
            os.chmod(fp, 0o644)


def http_status(url):
    ctx = ssl.create_default_context()
    req = urllib.request.Request(url, headers={"User-Agent": "agfo-deploy-center/" + AGENT_VERSION, "Cache-Control": "no-cache"})

    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    opener = urllib.request.build_opener(NoRedirect, urllib.request.HTTPSHandler(context=ctx))
    try:
        with opener.open(req, timeout=25) as r:
            return r.status, r.read(400000).decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        try:
            body = e.read(200000).decode("utf-8", "replace")
        except Exception:
            body = ""
        return e.code, body
    except Exception as exc:
        return 0, str(exc)


def error_log_paths(domain):
    return [p for p in ("/home/%s/logs/%s.error_log" % (domain, domain), "/home/%s/public_html/wp-content/debug.log" % domain)
            if os.path.isfile(p)]


def log_sizes(domain):
    return {p: os.path.getsize(p) for p in error_log_paths(domain)}


def new_fatals(domain, before, slug):
    found = []
    for p, size in before.items():
        try:
            with open(p, "rb") as fh:
                fh.seek(size)
                chunk = fh.read(2 * 1024 * 1024).decode("utf-8", "replace")
        except OSError:
            continue
        for line in chunk.splitlines():
            if "Fatal" in line and ("/plugins/%s/" % slug) in line:
                found.append(line[-400:])
    return found[:5]


def health(domain, slug, before_logs):
    problems = []
    st, body = http_status("https://%s/?agfo_dc=%d" % (domain, int(time.time())))
    if st not in (200, 301, 302, 304):
        problems.append("ana sayfa HTTP %s" % st)
    elif any(m in body for m in FATAL_MARKERS):
        problems.append("ana sayfada kritik hata metni")
    st2, body2 = http_status("https://%s/wp-login.php" % domain)
    if st2 not in (200, 301, 302, 403):  # 403: login may be geo/IP protected by SafeGuard
        problems.append("wp-login HTTP %s" % st2)
    elif any(m in body2 for m in FATAL_MARKERS):
        problems.append("wp-login'de kritik hata metni")
    fatals = new_fatals(domain, before_logs, slug)
    if fatals:
        problems.append("yeni PHP fatal: %s" % fatals[0][-200:])
    return {"ok": not problems, "home": st, "login": st2, "problems": problems}


def purge_cache(domain, user):
    wp = "/usr/bin/wp"
    php = None
    for v in ("lsphp83", "lsphp82", "lsphp84", "lsphp81"):
        cand = "/usr/local/lsws/%s/bin/php" % v
        if os.path.isfile(cand):
            php = cand
            break
    if not (php and os.path.isfile(wp) and user):
        return "skip"
    try:
        r = subprocess.run(["sudo", "-u", user, php, wp, "litespeed-purge", "all", "--path=/home/%s/public_html" % domain],
                           capture_output=True, timeout=60)
        return "ok" if r.returncode == 0 else "none"
    except Exception:
        return "none"


def backup_dir(domain, slug):
    d = os.path.join(BACKUPS, domain, slug)
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def prune_backups(domain, slug):
    d = backup_dir(domain, slug)
    files = sorted((f for f in os.listdir(d) if f.endswith(".tar.gz")), reverse=True)
    for f in files[KEEP_BACKUPS:]:
        try:
            os.remove(os.path.join(d, f))
        except OSError:
            pass


def act_deploy(req):
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    version = str(req.get("version", ""))[:40]
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    data = sys.stdin.buffer.read()
    if not data:
        raise ValueError("no package")
    pdir = os.path.join(s["root"], "wp-content", "plugins")
    target = os.path.join(pdir, slug)
    log = []
    if not s["user"]:
        raise ValueError("site owner unknown")
    # 1) unpack + verify into a staging dir inside wp-content (same filesystem -> atomic rename)
    stage = tempfile.mkdtemp(prefix=".agfo-dc-", dir=os.path.join(s["root"], "wp-content"))
    try:
        safe_extract(data, stage, slug)
        newdir = os.path.join(stage, slug)
        main, h = plugin_main(newdir)
        if not main:
            raise ValueError("package has no plugin header")
        if version and h.get("version") != version:
            raise ValueError("package version %s != %s" % (h.get("version"), version))
        digest, _ = tree_hash(newdir)
        if req.get("expect_hash") and digest != req["expect_hash"]:
            raise ValueError("package hash mismatch")
        chown_tree(newdir, s["user"])
        log.append("paket doğrulandı (%s)" % h.get("version"))
        # 2) backup current
        old_version = ""
        backup = ""
        if os.path.isdir(target):
            _, oh = plugin_main(target)
            old_version = oh.get("version", "")
            backup = os.path.join(backup_dir(domain, slug), "%s-%s.tar.gz" % (time.strftime("%Y%m%d%H%M%S"), re.sub(r"[^0-9A-Za-z._-]", "_", old_version or "x")))
            with tarfile.open(backup, "w:gz") as tf:
                tf.add(target, arcname=slug, filter=lambda ti: None if ti.issym() or ti.islnk() else ti)
            os.chmod(backup, 0o600)
            log.append("yedek: %s" % os.path.basename(backup))
        before_logs = log_sizes(domain)
        # 3) swap
        old_moved = ""
        if os.path.isdir(target):
            old_moved = os.path.join(stage, slug + ".old")
            os.rename(target, old_moved)
        os.rename(newdir, target)
        log.append("klasör değiştirildi %s -> %s" % (old_version or "-", h.get("version")))
        log.append("önbellek: %s" % purge_cache(domain, s["user"]))
        time.sleep(2)
        hc = health(domain, slug, before_logs)
        if not hc["ok"]:
            # 4) rollback
            broken = os.path.join(stage, slug + ".broken")
            os.rename(target, broken)
            if old_moved:
                os.rename(old_moved, target)
            purge_cache(domain, s["user"])
            log.append("SAĞLIK KONTROLÜ BAŞARISIZ: %s; eski sürüm geri yüklendi" % "; ".join(hc["problems"]))
            hc2 = health(domain, slug, log_sizes(domain))
            diag = safeguard("site_diag", {"domain": domain})
            return {"ok": False, "rolled_back": True, "site": domain, "slug": slug, "from": old_version,
                    "to": h.get("version"), "health": hc, "health_after_rollback": hc2, "log": log,
                    "diag": {k: diag.get(k) for k in list(diag)[:8]} if isinstance(diag, dict) else {}}
        sg = safeguard("integrity_scan", {"domain": domain, "mode": "footprint"})
        log.append("SafeGuard bütünlük taraması: %s" % ("yenilendi" if sg.get("ok") else "yok"))
        prune_backups(domain, slug)
        return {"ok": True, "site": domain, "slug": slug, "from": old_version, "to": h.get("version"),
                "hash": digest, "backup": backup, "health": hc, "log": log}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def act_backups(req):
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    d = backup_dir(domain, slug)
    return {"ok": True, "backups": sorted((f for f in os.listdir(d) if f.endswith(".tar.gz")), reverse=True)}


def act_rollback(req):
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    d = backup_dir(domain, slug)
    files = sorted((f for f in os.listdir(d) if f.endswith(".tar.gz")), reverse=True)
    name = str(req.get("backup") or (files[0] if files else ""))
    if not name or name not in files:
        raise ValueError("backup not found")
    with open(os.path.join(d, name), "rb") as fh:
        data = fh.read()
    stage = tempfile.mkdtemp(prefix=".agfo-dc-", dir=os.path.join(s["root"], "wp-content"))
    try:
        safe_extract(data, stage, slug)
        newdir = os.path.join(stage, slug)
        chown_tree(newdir, s["user"])
        target = os.path.join(s["root"], "wp-content", "plugins", slug)
        before_logs = log_sizes(domain)
        if os.path.isdir(target):
            os.rename(target, os.path.join(stage, slug + ".replaced"))
        os.rename(newdir, target)
        purge_cache(domain, s["user"])
        _, h = plugin_main(target)
        hc = health(domain, slug, before_logs)
        safeguard("integrity_scan", {"domain": domain, "mode": "footprint"})
        return {"ok": True, "site": domain, "slug": slug, "restored": name, "version": h.get("version"), "health": hc}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


ACTIONS = {"scan": act_scan, "pack": act_pack, "deploy": act_deploy, "rollback": act_rollback, "backups": act_backups}


def main():
    if os.geteuid() != 0:
        out({"ok": False, "error": "root required"})
        return 1
    os.makedirs(BACKUPS, mode=0o700, exist_ok=True)
    try:
        req = json.loads(base64.b64decode(sys.argv[1]).decode("utf-8")) if len(sys.argv) > 1 else {}
        fn = ACTIONS.get(str(req.get("action", "")))
        if not fn:
            raise ValueError("unknown action")
        out(fn(req))
        return 0
    except Exception as exc:
        out({"ok": False, "error": "%s: %s" % (type(exc).__name__, str(exc)[:500])})
        return 1


if __name__ == "__main__":
    sys.exit(main())
