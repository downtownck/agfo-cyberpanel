#!/usr/bin/env python3
"""AGFO Deploy Center agent: runs as root on each server (Netcup locally, Hetzner over SSH).

Reads one JSON request on argv[1] (base64) and, for some actions, a tar.gz on stdin.
Prints one JSON line. Python 3.8+ standard library only.

Actions:
  scan                         sites + plugins + themes (version, content hash)
  (pack/deploy/rollback/backups take kind: plugin|theme, default plugin)
  pack    {site, slug}         plugin dir as tar.gz on stdout (base64 framed)
  deploy  {site, slug, version, expect_hash?}  stdin = tar.gz with top folder <slug>
  rollback {site, slug, backup?}
  backups {site, slug}
  tools                        AGFO tools on this server (name, url with login token)
  guard_state {site?}          admin guard (mu-plugin) per site: version, hash, on/off, early crash loader
  guard_set {site, op}         install (file on stdin) | enable | disable | remove
  health  {sites?}             per site: HTTP, response time, SSL days, WP/PHP version, disk, recent fatals
"""
import base64
import calendar
import hashlib
import io
import ipaddress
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

AGENT_VERSION = "2.5.0"
STATE = "/var/lib/agfo/deploy-center-agent"
BACKUPS = os.path.join(STATE, "backups")
SG_SOCK = "/run/agfo-safeguard-console.sock"
SG_TOKEN = "/etc/agfo-safeguard-console/client.token"
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")  # 2.7.0: upper case folder names too
DOMAIN_RE = re.compile(r"^[a-z0-9.-]{3,253}$")
HEADER_KEYS = {"Plugin Name": "name", "Version": "version", "Text Domain": "text_domain", "Author": "author"}
THEME_KEYS = {"Theme Name": "name", "Version": "version", "Template": "template", "Text Domain": "text_domain", "Author": "author"}
KINDS = {"plugin": "plugins", "theme": "themes"}  # 1.1.0: themes are deployed like plugins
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


def read_header(path, keys=None):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read(8192)
    except OSError:
        return {}
    res = {}
    for key, name in (keys or HEADER_KEYS).items():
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


def theme_main(tdir):
    p = os.path.join(tdir, "style.css")
    if os.path.isfile(p):
        h = read_header(p, THEME_KEYS)
        if h.get("name"):
            return "style.css", h
    return None, {}


def item_main(kind, d):
    return theme_main(d) if kind == "theme" else plugin_main(d)


def req_kind(req):
    kind = str(req.get("kind") or "plugin")
    if kind not in KINDS:
        raise ValueError("invalid kind")
    return kind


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


def scan_dir(root, kind):
    base = os.path.join(root, "wp-content", KINDS[kind])
    out = {}
    try:
        entries = sorted(os.listdir(base))
    except OSError:
        entries = []
    for slug in entries:
        p = os.path.join(base, slug)
        if not os.path.isdir(p) or os.path.islink(p) or not SLUG_RE.match(slug):
            continue
        main, h = item_main(kind, p)
        if not main:
            continue
        digest, files = tree_hash(p)
        out[slug] = {"name": h.get("name", slug), "version": h.get("version", ""), "main": main,
                     "hash": digest, "files": files, "author": h.get("author", "")[:80]}
        if kind == "theme" and h.get("template"):
            out[slug]["template"] = h["template"]
    return out


def wp_cli(s, *args, timeout=60):
    php = next((c for c in ("/usr/local/lsws/lsphp83/bin/php", "/usr/local/lsws/lsphp82/bin/php", "/usr/local/lsws/lsphp84/bin/php") if os.path.isfile(c)), None)
    if not php or not os.path.isfile("/usr/bin/wp"):
        return None
    try:
        return subprocess.run(["sudo", "-u", s["user"], php, "/usr/bin/wp"] + list(args) + ["--path=" + s["root"]], capture_output=True, timeout=timeout)
    except Exception:
        return None


PHP_CANDIDATES = ("/usr/local/lsws/lsphp83/bin/php", "/usr/local/lsws/lsphp82/bin/php", "/usr/local/lsws/lsphp84/bin/php", "/usr/bin/php")


def wp_php(s, code, timeout=60):
    """Run PHP with WordPress SHORTINIT (options + $wpdb) as the site user; works without wp-cli. Returns stdout or None."""
    php = next((c for c in PHP_CANDIDATES if os.path.isfile(c)), None)
    if not php or not s.get("user"):
        return None
    boot = "error_reporting(0);define('SHORTINIT',true);chdir(%s);require 'wp-load.php';" % json.dumps(s["root"])
    try:
        r = subprocess.run(["sudo", "-u", s["user"], php, "-r", boot + code], capture_output=True, timeout=timeout)
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    except Exception:
        return None


def site_state(s):
    out = wp_php(s, "echo json_encode(array('stylesheet'=>get_option('stylesheet'),'template'=>get_option('template'),'active'=>array_values((array)get_option('active_plugins',array()))));")
    try:
        return json.loads(out or "{}")
    except ValueError:
        return {}


def active_theme(domain, s):
    v = str(site_state(s).get("stylesheet") or "")
    return v if SLUG_RE.match(v) else ""


def active_plugins(domain, s):
    out = []
    for p in site_state(s).get("active") or []:
        slug = str(p).split("/")[0]
        if SLUG_RE.match(slug):
            out.append(slug)
    return out


def set_plugin_active(s, slug, on):
    """Toggle a plugin in active_plugins without running hooks (used when wp-cli is missing)."""
    code = ("$a=(array)get_option('active_plugins',array());$s=%s;$on=%s;$a=array_values(array_filter($a,function($p)use($s){return strpos($p,$s.'/')!==0;}));"
            "if($on){foreach(glob(WP_CONTENT_DIR.'/plugins/'.$s.'/*.php') as $f){$h=file_get_contents($f,false,null,0,8192);if(preg_match('/Plugin Name:/i',$h)){$a[]=$s.'/'.basename($f);break;}}}"
            "update_option('active_plugins',$a);echo 'ok';") % (json.dumps(slug), "true" if on else "false")
    return (wp_php(s, code) or "").strip() == "ok"


def act_scan(req):
    res = {}
    for d, s in discover_sites().items():
        res[d] = {"root": s["root"], "user": s["user"], "source": s["source"],
                  "plugins": scan_dir(s["root"], "plugin"), "themes": scan_dir(s["root"], "theme"),
                  "active_theme": active_theme(d, s),
                  "active_plugins": active_plugins(d, s)}
    return {"ok": True, "agent": AGENT_VERSION, "host": socket.gethostname(), "sites": res}


def act_pack(req):
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    kind = req_kind(req)
    p = os.path.join(s["root"], "wp-content", KINDS[kind], slug)
    if not os.path.isdir(p):
        raise ValueError("%s not on site" % kind)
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


def new_fatals(domain, before, slug, kind="plugin"):
    found = []
    for p, size in before.items():
        try:
            with open(p, "rb") as fh:
                fh.seek(size)
                chunk = fh.read(2 * 1024 * 1024).decode("utf-8", "replace")
        except OSError:
            continue
        for line in chunk.splitlines():
            if "Fatal" in line and ("/%s/%s/" % (KINDS[kind], slug)) in line:
                found.append(line[-400:])
    return found[:5]


def health(domain, slug, before_logs, kind="plugin"):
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
    fatals = new_fatals(domain, before_logs, slug, kind)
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


def backup_dir(domain, slug, kind="plugin"):
    d = os.path.join(BACKUPS, domain, slug if kind == "plugin" else "theme-" + slug)
    os.makedirs(d, mode=0o700, exist_ok=True)
    return d


def prune_backups(domain, slug, kind="plugin"):
    d = backup_dir(domain, slug, kind)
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
    kind = req_kind(req)
    pdir = os.path.join(s["root"], "wp-content", KINDS[kind])
    target = os.path.join(pdir, slug)
    log = []
    if not s["user"]:
        raise ValueError("site owner unknown")
    # 1) unpack + verify into a staging dir inside wp-content (same filesystem -> atomic rename)
    stage = tempfile.mkdtemp(prefix=".agfo-dc-", dir=os.path.join(s["root"], "wp-content"))
    try:
        safe_extract(data, stage, slug)
        newdir = os.path.join(stage, slug)
        main, h = item_main(kind, newdir)
        if not main:
            raise ValueError("package has no %s header" % kind)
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
            _, oh = item_main(kind, target)
            old_version = oh.get("version", "")
            if req.get("backup", True):
                backup = os.path.join(backup_dir(domain, slug, kind), "%s-%s.tar.gz" % (time.strftime("%Y%m%d%H%M%S"), re.sub(r"[^0-9A-Za-z._-]", "_", old_version or "x")))
                with tarfile.open(backup, "w:gz") as tf:
                    tf.add(target, arcname=slug, filter=lambda ti: None if ti.issym() or ti.islnk() else ti)
                os.chmod(backup, 0o600)
                log.append("yedek: %s" % os.path.basename(backup))
            else:
                log.append("yedek alınmadı (seçilmedi)")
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
        hc = health(domain, slug, before_logs, kind)
        if not hc["ok"]:
            # 4) rollback
            broken = os.path.join(stage, slug + ".broken")
            os.rename(target, broken)
            if old_moved:
                os.rename(old_moved, target)
            purge_cache(domain, s["user"])
            log.append("SAĞLIK KONTROLÜ BAŞARISIZ: %s; eski sürüm geri yüklendi" % "; ".join(hc["problems"]))
            hc2 = health(domain, slug, log_sizes(domain), kind)
            diag = safeguard("site_diag", {"domain": domain})
            return {"ok": False, "rolled_back": True, "site": domain, "slug": slug, "from": old_version,
                    "to": h.get("version"), "health": hc, "health_after_rollback": hc2, "log": log,
                    "diag": {k: diag.get(k) for k in list(diag)[:8]} if isinstance(diag, dict) else {}}
        sg = safeguard("integrity_scan", {"domain": domain, "mode": "footprint"})
        log.append("SafeGuard bütünlük taraması: %s" % ("yenilendi" if sg.get("ok") else "yok"))
        prune_backups(domain, slug, kind)
        return {"ok": True, "kind": kind, "site": domain, "slug": slug, "from": old_version, "to": h.get("version"),
                "hash": digest, "backup": backup, "health": hc, "log": log}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def act_backups(req):
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    kind = req_kind(req)
    d = backup_dir(domain, slug, kind)
    return {"ok": True, "backups": sorted((f for f in os.listdir(d) if f.endswith(".tar.gz")), reverse=True)}


def act_removed(req):
    """Items taken off a site that can be put back: newest backup of every slug that is no longer on the site."""
    domain, s = site_of(req.get("site"))
    kind = req_kind(req)
    base = os.path.join(BACKUPS, domain)
    out = []
    for name in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        is_theme = name.startswith("theme-")
        if is_theme != (kind == "theme"):
            continue
        slug = name[6:] if is_theme else name
        if not SLUG_RE.match(slug) or os.path.isdir(os.path.join(s["root"], "wp-content", KINDS[kind], slug)):
            continue
        files = sorted((f for f in os.listdir(os.path.join(base, name)) if f.endswith(".tar.gz")), reverse=True)
        if files:
            out.append({"slug": slug, "backup": files[0]})
    return {"ok": True, "removed": out}


def act_rollback(req):
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    kind = req_kind(req)
    d = backup_dir(domain, slug, kind)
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
        target = os.path.join(s["root"], "wp-content", KINDS[kind], slug)
        before_logs = log_sizes(domain)
        replaced = os.path.join(stage, slug + ".replaced")
        if os.path.isdir(target):
            os.rename(target, replaced)
        os.rename(newdir, target)
        purge_cache(domain, s["user"])
        _, h = item_main(kind, target)
        if kind == "plugin" and req.get("activate"):
            r = wp_cli(s, "plugin", "activate", slug, "--skip-themes")
            if not (r and r.returncode == 0):
                set_plugin_active(s, slug, True)
        time.sleep(2)
        hc = health(domain, slug, before_logs, kind)
        if not hc["ok"]:  # 2.7.0: a backup that breaks the site is taken back out
            os.rename(target, os.path.join(stage, slug + ".broken"))
            if os.path.isdir(replaced):
                os.rename(replaced, target)
            purge_cache(domain, s["user"])
            return {"ok": False, "rolled_back": True, "site": domain, "slug": slug, "health": hc,
                    "error": "site hata verdi (%s); eski durumuna döndü" % "; ".join(hc["problems"])[:200]}
        safeguard("integrity_scan", {"domain": domain, "mode": "footprint"})
        digest, files = tree_hash(target)
        return {"ok": True, "site": domain, "slug": slug, "restored": name, "version": h.get("version"), "health": hc,
                "item": {"name": h.get("name", slug), "version": h.get("version", ""), "hash": digest, "files": files,
                         "author": h.get("author", "")[:80]}}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


def act_remove(req):
    """Remove a plugin/theme from one site: back it up, deactivate (plugins), move the folder out, check health.
    The site's database data is left in place (no uninstall hooks), so a restore brings it back as it was."""
    domain, s = site_of(req.get("site"))
    slug = str(req.get("slug", ""))
    if not SLUG_RE.match(slug):
        raise ValueError("invalid slug")
    kind = req_kind(req)
    target = os.path.join(s["root"], "wp-content", KINDS[kind], slug)
    if not os.path.isdir(target) or os.path.islink(target):
        raise ValueError("%s not on site" % kind)
    # 2.7.0: clean-up of inactive plugins must not take one that was switched on after the last scan.
    if kind == "plugin" and req.get("inactive_only"):
        cur = _wpr_json(s, "option", "get", "active_plugins", default=None)
        if cur is None:
            raise ValueError("etkin eklentiler okunamadı, kaldırılmadı")
        if any(str(p).split("/")[0] == slug for p in (cur.values() if isinstance(cur, dict) else cur)):
            raise ValueError("eklenti etkin, kaldırılmadı")
    if kind == "theme":
        cur = active_theme(domain, s)
        parent = ""
        if cur:
            _, ch = theme_main(os.path.join(s["root"], "wp-content", "themes", cur))
            parent = ch.get("template", "")
        if slug in (cur, parent):
            raise ValueError("aktif tema (ya da onun ana teması) kaldırılamaz")
    log = []
    _, oh = item_main(kind, target)
    backup = ""
    if req.get("backup", True):
        backup = os.path.join(backup_dir(domain, slug, kind), "%s-%s-removed.tar.gz" % (time.strftime("%Y%m%d%H%M%S"), re.sub(r"[^0-9A-Za-z._-]", "_", oh.get("version", "") or "x")))
        with tarfile.open(backup, "w:gz") as tf:
            tf.add(target, arcname=slug, filter=lambda ti: None if ti.issym() or ti.islnk() else ti)
        os.chmod(backup, 0o600)
        log.append("yedek: %s" % os.path.basename(backup))
    else:
        log.append("yedek alınmadı (seçilmedi)")
    was_active = False
    if kind == "plugin":
        was_active = slug in active_plugins(domain, s)
        if was_active:
            r = wp_cli(s, "plugin", "deactivate", slug, "--skip-themes")
            done = bool(r and r.returncode == 0) or set_plugin_active(s, slug, False)
            log.append("pasifleştirildi" if done else "pasifleştirme yanıt vermedi")
    before_logs = log_sizes(domain)
    stage = tempfile.mkdtemp(prefix=".agfo-dc-", dir=os.path.join(s["root"], "wp-content"))
    try:
        moved = os.path.join(stage, slug)
        os.rename(target, moved)
        log.append("klasör kaldırıldı")
        purge_cache(domain, s["user"])
        time.sleep(2)
        hc = health(domain, slug, before_logs, kind)
        if not hc["ok"]:
            os.rename(moved, target)
            if kind == "plugin" and was_active:
                r = wp_cli(s, "plugin", "activate", slug, "--skip-themes")
                if not (r and r.returncode == 0):
                    set_plugin_active(s, slug, True)
            purge_cache(domain, s["user"])
            log.append("SAĞLIK KONTROLÜ BAŞARISIZ: %s; geri konuldu" % "; ".join(hc["problems"]))
            return {"ok": False, "rolled_back": True, "site": domain, "slug": slug, "kind": kind, "health": hc, "log": log}
        safeguard("integrity_scan", {"domain": domain, "mode": "footprint"})
        return {"ok": True, "site": domain, "slug": slug, "kind": kind, "was_active": was_active, "backup": backup, "health": hc, "log": log}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ------------------------------------------------------------------ 2.0.0: tools + health
TOOL_DEFS = [
    # slug, label, group, config path, token keys, url suffix, unit
    ("agfo-file-manager", "File Manager", "Dosya ve terminal", "/opt/agfo-file-manager/config/config.json", "t", "", "agfo-file-manager"),
    ("agfo-ssh-terminal", "SSH Terminal", "Dosya ve terminal", "/opt/agfo-ssh-terminal/config/config.json", "t", "&open=root", "agfo-ssh-terminal"),
    ("agfo-backrest", "AGFO Backup", "Yedek", "/etc/agfo-backrest/proxy.json", "t", "", "agfo-backrest-proxy"),
    ("agfo-firewall-ai", "Firewall AI", "Güvenlik", "/opt/agfo-firewall-ai/config/config.json", "t", "", "agfo-firewall-ai"),
    ("agfo-dns", "DNS", "Alan adı", "/opt/agfo-dns/config/config.json", "t", "", "agfo-dns"),
    ("agfo-domains", "Domains", "Alan adı", "/opt/agfo-domains/config/config.json", "t", "", "agfo-domains"),
    ("agfo-domain-manager", "Domain Manager", "Alan adı", "/var/lib/agfo/domain-manager/panel-config.json", "token", "", "agfo-domain-manager-panel"),
    ("agfo-app-store", "App Store", "Kurulum", "/opt/agfo-app-store/config/config.json", "t", "", "agfo-app-store"),
]
CP_PAGES = [
    ("package-runner", "Package Runner", "Kurulum", "/package-runner/", "agfoPackageRunner"),
    ("wp-backup", "WordPress Backup", "Yedek", "/wp-backup/", "agfoWPBackup"),
    ("safeguard", "SafeGuard", "Güvenlik", "/agfoSafeGuardServer/", "agfoSafeGuardServer"),
    ("egitim-studyosu", "Eğitim Stüdyosu", "Eğitim", "/egitim-studyosu/", "agfoEgitimStudyosuProxy"),
    ("nas-link", "NAS Link", "Yedek", "/nas-link/", "agfoNASLink"),
]


def unit_active(unit):
    try:
        return subprocess.run(["systemctl", "is-active", "--quiet", unit], timeout=10).returncode == 0
    except Exception:
        return False


def cp_host():
    for d in ("/etc/letsencrypt/live/agfocert.net", "/etc/letsencrypt/live/agfo.app"):
        if os.path.isdir(d):
            return os.path.basename(d)
    return socket.getfqdn()


def act_tools(req):
    host = cp_host()
    tools = []
    for slug, label, group, path, tparam, suffix, unit in TOOL_DEFS:
        if not os.path.isfile(path) or not unit_active(unit):
            continue
        try:
            c = json.load(open(path, encoding="utf-8"))
        except Exception:
            continue
        auth = c.get("auth") or {}
        tok = auth.get("login_token") or c.get("login_token") or ""
        base = c.get("public_url") or ("https://%s:%s/" % (host, c.get("port") or ""))
        if not base.endswith("/"):
            base += "/"
        url = base + ("?%s=%s%s" % (tparam, tok, suffix) if tok else "")
        tools.append({"slug": slug, "label": label, "group": group, "url": url, "kind": "panel"})
    for slug, label, group, path, app in CP_PAGES:
        if os.path.isdir("/usr/local/CyberCP/" + app):
            tools.append({"slug": slug, "label": label, "group": group, "url": "https://%s:8090%s" % (host, path), "kind": "cyberpanel"})
    return {"ok": True, "host": host, "tools": tools}


def ssl_days(domain):
    try:
        ctx = ssl.create_default_context()
        with socket.create_connection((domain, 443), timeout=8) as sock:
            with ctx.wrap_socket(sock, server_hostname=domain) as ss:
                cert = ss.getpeercert()
        exp = ssl.cert_time_to_seconds(cert["notAfter"])
        return int((exp - time.time()) // 86400), ""
    except ssl.SSLCertVerificationError as exc:
        return None, "geçersiz: " + str(exc.verify_message or exc)[:80]
    except Exception as exc:
        return None, type(exc).__name__


def wp_version(root):
    try:
        txt = open(os.path.join(root, "wp-includes", "version.php"), encoding="utf-8", errors="replace").read()
        m = re.search(r"\$wp_version\s*=\s*'([^']+)'", txt)
        return m.group(1) if m else ""
    except OSError:
        return ""


def php_version(domain):
    for p in ("/usr/local/lsws/conf/vhosts/%s/vhost.conf" % domain,):
        try:
            m = re.search(r"lsphp(\d)(\d+)", open(p, encoding="utf-8", errors="replace").read())
            if m:
                return "%s.%s" % (m.group(1), m.group(2))
        except OSError:
            pass
    return ""


def disk_bytes(root):
    try:
        r = subprocess.run(["du", "-sb", root], capture_output=True, timeout=25)
        return int(r.stdout.split()[0])
    except Exception:
        return None


LOG_TIME_RE = re.compile(r"^\[(\d{2})-([A-Z][a-z]{2})-(\d{4}) (\d{2}):(\d{2}):(\d{2})(?: ([A-Za-z0-9_+:/-]+))?\]")
LOG_TIME2_RE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})")
MONTHS = {m: i + 1 for i, m in enumerate("Jan Feb Mar Apr May Jun Jul Aug Sep Oct Nov Dec".split())}


def log_time(line):
    """Epoch of a log line: PHP "[19-Dec-2026 11:54:53 UTC]" or web server "2026-12-19 11:54:53" (server time)."""
    m = LOG_TIME_RE.match(line)
    try:
        if m:
            d, mon, y, hh, mm, ss, tz = m.groups()
            parts = (int(y), MONTHS[mon], int(d), int(hh), int(mm), int(ss))
            if tz and tz not in ("UTC", "GMT"):
                try:
                    from datetime import datetime
                    from zoneinfo import ZoneInfo  # Python 3.9+; 3.8 falls back to UTC
                    return datetime(*parts, tzinfo=ZoneInfo(tz)).timestamp()
                except Exception:
                    pass
            return calendar.timegm(parts + (0, 0, 0))
        m = LOG_TIME2_RE.match(line)
        if m:
            return time.mktime(tuple(int(x) for x in m.groups()) + (0, 0, -1))
    except (KeyError, ValueError, OverflowError):
        pass
    return None


def recent_fatals(domain, hours=24):
    since = time.time() - hours * 3600
    count, last = 0, ""
    for p in error_log_paths(domain):
        try:
            if os.path.getmtime(p) < since:
                continue
            with open(p, "rb") as fh:
                size = os.path.getsize(p)
                fh.seek(max(0, size - 512 * 1024))
                chunk = fh.read().decode("utf-8", "replace")
        except OSError:
            continue
        stamp = None
        for line in chunk.splitlines():
            ts = log_time(line)
            if ts is not None:
                stamp = ts
            # 2.6.0: count by the line's own time; a recently touched file may hold old errors.
            if ("PHP Fatal" in line or "Fatal error" in line) and stamp is not None and stamp >= since:
                count += 1
                last = line[-300:]
    return count, last


def http_probe(domain):
    t0 = time.time()
    st, body = http_status("https://%s/" % domain)
    ms = int((time.time() - t0) * 1000)
    fatal = any(m in body for m in FATAL_MARKERS) if st == 200 else False
    return st, ms, fatal


def act_health(req):
    want = set(req.get("sites") or [])
    from concurrent.futures import ThreadPoolExecutor

    def one(item):
        d, s = item
        st, ms, fatal_page = http_probe(d)
        days, ssl_err = ssl_days(d)
        nfat, last = recent_fatals(d)
        return {"site": d, "http": st, "ms": ms, "fatal_page": fatal_page, "ssl_days": days, "ssl_error": ssl_err,
                "wp": wp_version(s["root"]), "php": php_version(d), "disk": disk_bytes(s["root"]),
                "fatals_24h": nfat, "last_fatal": last}
    items = [(d, s) for d, s in sorted(discover_sites().items()) if not want or d in want]
    with ThreadPoolExecutor(max_workers=6) as ex:
        rows = list(ex.map(one, items))
    try:
        st = os.statvfs("/home")
        free = {"free": st.f_bavail * st.f_frsize, "total": st.f_blocks * st.f_frsize}
    except OSError:
        free = {}
    return {"ok": True, "sites": rows, "disk": free, "at": time.strftime("%Y-%m-%d %H:%M")}



# ------------------------------------------------------------------ WP yedekleri (AGFO WordPress Backup motoru)
WPB_CTL = "/usr/local/sbin/agfo-wpbackupctl"
WPB_DATA = "/var/lib/agfo-wpbackup"
WPB_BACKUPS = "/var/backups/agfo-wordpress"
WPB_DOM = re.compile(r"^[A-Za-z0-9][A-Za-z0-9.-]*[A-Za-z0-9]$")
WPB_ID = re.compile(r"^[0-9]{8}-[0-9]{6}-[a-f0-9]{8}$")


def _wpb_ready():
    if not os.access(WPB_CTL, os.X_OK):
        raise RuntimeError("WP yedek motoru bu sunucuda kurulu değil")
    for d in (WPB_DATA + "/logs", WPB_DATA + "/jobs", WPB_BACKUPS):
        os.makedirs(d, exist_ok=True)


def _wpb_dom(v):
    v = str(v or "")
    if not WPB_DOM.match(v):
        raise ValueError("Geçersiz alan adı")
    return v


def _wpb_comps(v):
    comps = [c for c in (v or []) if c in ("files", "database")]
    if not comps:
        raise ValueError("En az bir bileşen seçin")
    return ",".join(dict.fromkeys(comps))


def _wpb_manifest(path):
    try:
        with open(os.path.join(path, "manifest.json"), encoding="utf-8") as fh:
            return json.load(fh)
    except Exception:
        return None


def _wpb_size(path):
    total = 0
    for root, _, files in os.walk(path):
        for f in files:
            try:
                total += os.path.getsize(os.path.join(root, f))
            except OSError:
                pass
    return total


def _wpb_jobs(domain, bid, log=False):
    safe = domain.replace(".", "_")
    out = []
    for op in ("backup", "restore"):
        lp = os.path.join(WPB_DATA, "logs", "%s-%s-%s.log" % (op, safe, bid))
        ep = os.path.join(WPB_DATA, "jobs", "%s-%s-%s.exit" % (op, safe, bid))
        if not os.path.exists(lp) and not os.path.exists(ep):
            continue
        status, code = "running", None
        if os.path.exists(ep):
            code = open(ep).read().strip()
            status = "done" if code == "0" else "failed"
        raw = open(lp, errors="replace").read() if os.path.exists(lp) else ""
        row = {"op": op, "status": status, "code": code}
        cps = [int(x) for x in re.findall(r"PROGRESS (\d+)", raw)]
        tm = re.search(r"PROGRESS_TOTAL (\d+)", raw)
        if status == "running" and tm and int(tm.group(1)) > 0 and cps:
            row["percent"] = min(99, int(cps[-1] * 10240 * 100 / int(tm.group(1))))
        if log:
            row["log"] = "\n".join(l for l in raw.splitlines() if "PROGRESS" not in l)[-20000:]
        out.append(row)
    return out


def _wpb_backups(domain):
    base = os.path.join(WPB_BACKUPS, domain)
    rows = []
    if not os.path.isdir(base):
        return rows
    for name in sorted(os.listdir(base), reverse=True):
        p = os.path.join(base, name)
        if not WPB_ID.match(name) or not os.path.isdir(p):
            continue
        m = _wpb_manifest(p) or {}
        rows.append({"id": name, "created": m.get("created_at", ""), "kind": m.get("kind", ""),
                     "components": m.get("components", []), "wp": m.get("wordpress_version", ""),
                     "size": _wpb_size(p), "ready": bool(m), "jobs": _wpb_jobs(domain, name)})
    return rows


def act_wpb_sites(req):
    _wpb_ready()
    r = subprocess.run([WPB_CTL, "list-sites"], capture_output=True, text=True, timeout=60)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr).strip()[-300:] or "list-sites")
    sites = json.loads(r.stdout or "[]")
    for site in sites:
        b = _wpb_backups(site["domain"])
        site["count"] = len(b)
        site["last"] = next((x["created"] for x in b if x["ready"] and x["kind"] != "pre-restore"), "")
        site["running"] = any(j["status"] == "running" for x in b[:5] for j in x["jobs"])
    return {"ok": True, "sites": sites}


def act_wpb_list(req):
    _wpb_ready()
    return {"ok": True, "backups": _wpb_backups(_wpb_dom(req.get("domain")))}


def act_wpb_job(req):
    _wpb_ready()
    domain, bid = _wpb_dom(req.get("domain")), str(req.get("id") or "")
    if not WPB_ID.match(bid):
        raise ValueError("Geçersiz yedek")
    return {"ok": True, "jobs": _wpb_jobs(domain, bid, log=True), "manifest": _wpb_manifest(os.path.join(WPB_BACKUPS, domain, bid))}


def act_wpb_create(req):
    _wpb_ready()
    domain, comps = _wpb_dom(req.get("domain")), _wpb_comps(req.get("components"))
    bid = time.strftime("%Y%m%d-%H%M%S") + "-" + os.urandom(4).hex()
    r = subprocess.run([WPB_CTL, "queue-backup", domain, bid, comps], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr).strip()[-300:])
    return {"ok": True, "id": bid}


def act_wpb_restore(req):
    _wpb_ready()
    if req.get("confirm") != "RESTORE":
        raise ValueError("Onay gerekli")
    domain, bid = _wpb_dom(req.get("domain")), str(req.get("id") or "")
    if not WPB_ID.match(bid):
        raise ValueError("Geçersiz yedek")
    m = _wpb_manifest(os.path.join(WPB_BACKUPS, domain, bid))
    if not m:
        raise ValueError("Yedek bulunamadı")
    comps = _wpb_comps([c for c in (req.get("components") or []) if c in (m.get("components") or [])])
    r = subprocess.run([WPB_CTL, "queue-restore", domain, bid, comps], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError((r.stdout + r.stderr).strip()[-300:])
    return {"ok": True, "id": bid}


def _serves_app(domain, root):
    """A site that runs another program (a proxy or a Laravel app, e.g. Domain Center, AGFO Panel): never offered for WordPress."""
    if os.path.exists(os.path.join(root, "artisan")):
        return True
    try:
        with open("/usr/local/lsws/conf/vhosts/%s/vhost.conf" % domain, encoding="utf-8", errors="replace") as fh:
            return bool(re.search(r"^context\s+/\s*\{[^}]*type\s+proxy", fh.read(), re.M))
    except OSError:
        return False


def act_wp_free(req):
    """CyberPanel sites without WordPress (candidates for WP kur)."""
    out = []
    for name in sorted(os.listdir("/home")):
        root = os.path.join("/home", name, "public_html")
        if WPB_DOM.match(name) and "." in name and os.path.isdir(root) and not os.path.exists(os.path.join(root, "wp-config.php")):
            try:
                items = len(os.listdir(root))
            except OSError:
                items = -1
            if not _serves_app(name, root):
                out.append({"domain": name, "items": items})
    return {"ok": True, "sites": out}


# ------------------------------------------------------------------ şablon site (agfo.site → yeni site)
def _wpout(s, *args, timeout=120):
    r = wp_cli(s, *args, timeout=timeout)
    if r is None:
        raise RuntimeError("wp-cli yok")
    if r.returncode != 0:
        raise RuntimeError("wp %s: %s" % (args[0], (r.stderr or r.stdout).decode("utf-8", "replace").strip()[-300:]))
    return r.stdout.decode("utf-8", "replace")


def act_tpl_export(req):
    domain, s = site_of(req.get("site"))
    parts = set(req.get("parts") or [])
    skip = set(req.get("skip_plugins") or [])
    man = {"source": domain, "theme": "", "parent": "", "plugins": [], "pages": 0, "front": ""}
    buf = io.BytesIO()
    nofollow = lambda ti: None if ti.issym() or ti.islnk() else ti
    with tarfile.open(fileobj=buf, mode="w:gz") as tf:
        if "theme" in parts:
            man["theme"] = _wpout(s, "option", "get", "stylesheet").strip()
            man["parent"] = _wpout(s, "option", "get", "template").strip()
            for slug in dict.fromkeys([man["parent"], man["theme"]]):
                if SLUG_RE.match(slug or ""):
                    tf.add(os.path.join(s["root"], "wp-content", "themes", slug), arcname="themes/" + slug, filter=nofollow)
            mods = wp_cli(s, "option", "get", "theme_mods_" + man["theme"], "--format=json")
            data = mods.stdout if mods is not None and mods.returncode == 0 else b"{}"
            ti = tarfile.TarInfo("theme_mods.json"); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
        if "plugins" in parts:
            names = [n.strip() for n in _wpout(s, "plugin", "list", "--status=active", "--field=name").splitlines() if n.strip()]
            for slug in names:
                d = os.path.join(s["root"], "wp-content", "plugins", slug)
                if SLUG_RE.match(slug) and slug not in skip and os.path.isdir(d):
                    tf.add(d, arcname="plugins/" + slug, filter=nofollow)
                    man["plugins"].append(slug)
        if "pages" in parts:
            xml = _wpout(s, "export", "--post_type=page", "--stdout", timeout=300).encode("utf-8")
            ti = tarfile.TarInfo("pages.xml"); ti.size = len(xml); tf.addfile(ti, io.BytesIO(xml))
            man["pages"] = int(_wpout(s, "post", "list", "--post_type=page", "--post_status=publish", "--format=count").strip() or 0)
            if _wpout(s, "option", "get", "show_on_front").strip() == "page":
                pid = _wpout(s, "option", "get", "page_on_front").strip()
                if pid.isdigit() and pid != "0":
                    man["front"] = _wpout(s, "post", "get", pid, "--field=post_name").strip()
        data = json.dumps(man).encode()
        ti = tarfile.TarInfo("manifest.json"); ti.size = len(data); tf.addfile(ti, io.BytesIO(data))
    raw = buf.getvalue()
    if len(raw) > 300 * 1024 * 1024:
        raise ValueError("şablon çok büyük")
    return {"ok": True, "manifest": man, "size": len(raw), "tar_b64": base64.b64encode(raw).decode()}


def act_tpl_import(req):
    domain, s = site_of(req.get("site"))
    if not s["user"]:
        raise ValueError("site owner unknown")
    data = sys.stdin.buffer.read()
    if not data:
        raise ValueError("şablon yok")
    log = []
    say = log.append
    content = os.path.join(s["root"], "wp-content")
    stage = tempfile.mkdtemp(prefix=".agfo-tpl-", dir=content)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    bdir = os.path.join(BACKUPS, domain, "template-" + stamp)
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tf:
            for m in tf.getmembers():
                name = os.path.normpath(m.name)
                if name.startswith("..") or os.path.isabs(name) or m.issym() or m.islnk() or m.isdev():
                    raise ValueError("şablonda güvensiz yol: %s" % m.name)
            tf.extractall(stage)
        man = json.load(open(os.path.join(stage, "manifest.json")))
        st0 = http_probe(domain)
        # 1) dosyalar: aynı adlı tema/eklenti yedeklenir, sonra yerine konur
        for kind in ("themes", "plugins"):
            src = os.path.join(stage, kind)
            if not os.path.isdir(src):
                continue
            for slug in sorted(os.listdir(src)):
                if not SLUG_RE.match(slug):
                    continue
                dst = os.path.join(content, kind, slug)
                if os.path.exists(dst):
                    os.makedirs(os.path.join(bdir, kind), mode=0o700, exist_ok=True)
                    shutil.move(dst, os.path.join(bdir, kind, slug))
                    say("yedeklendi: %s/%s" % (kind, slug))
                shutil.move(os.path.join(src, slug), dst)
                chown_tree(dst, s["user"])
                say("kopyalandı: %s/%s" % (kind, slug))
        # 2) tema
        if man.get("theme"):
            _wpout(s, "theme", "activate", man["theme"])
            say("tema etkin: %s" % man["theme"])
            mods = os.path.join(stage, "theme_mods.json")
            if os.path.isfile(mods) and os.path.getsize(mods) > 2:
                tmp = os.path.join(content, ".agfo-mods-%s.json" % stamp)
                shutil.copy(mods, tmp)
                os.chown(tmp, pwd.getpwnam(s["user"]).pw_uid, -1)
                r = wp_cli(s, "eval", "update_option('theme_mods_' . get_stylesheet(), json_decode(file_get_contents('%s'), true));" % tmp)
                os.remove(tmp)
                say("tema ayarları aktarıldı" if r is not None and r.returncode == 0 else "tema ayarları aktarılamadı")
        # 3) eklentiler: tek tek etkinleştir, site bozulursa o eklentiyi kapat
        failed = []
        for slug in man.get("plugins") or []:
            r = wp_cli(s, "plugin", "activate", slug, timeout=120)
            st, _, fatal = http_probe(domain)
            if r is None or r.returncode != 0 or fatal or (st >= 500 and st0[0] < 500):
                wp_cli(s, "plugin", "deactivate", slug)
                failed.append(slug)
                say("etkinleştirilemedi, kapatıldı: %s" % slug)
            else:
                say("eklenti etkin: %s" % slug)
        # 4) sayfalar
        pages = os.path.join(stage, "pages.xml")
        if os.path.isfile(pages):
            chk = wp_cli(s, "plugin", "is-installed", "wordpress-importer")
            if chk is None or chk.returncode != 0:
                _wpout(s, "plugin", "install", "wordpress-importer", timeout=300)
            wp_cli(s, "plugin", "activate", "wordpress-importer")
            tmp = os.path.join(content, ".agfo-pages-%s.xml" % stamp)
            shutil.copy(pages, tmp); os.chown(tmp, pwd.getpwnam(s["user"]).pw_uid, -1)
            try:
                _wpout(s, "import", tmp, "--authors=skip", timeout=900)
            finally:
                os.remove(tmp)
            say("sayfalar aktarıldı")
            if man.get("front"):
                pid = _wpout(s, "post", "list", "--post_type=page", "--name=" + man["front"], "--field=ID").strip().splitlines()
                if pid and pid[0].isdigit():
                    _wpout(s, "option", "update", "show_on_front", "page")
                    _wpout(s, "option", "update", "page_on_front", pid[0])
                    say("ana sayfa: %s" % man["front"])
        purge_cache(domain, s["user"])
        st, ms, fatal = http_probe(domain)
        say("site: HTTP %s, %d ms%s" % (st, ms, ", HATA SAYFASI" if fatal else ""))
        return {"ok": True, "log": log, "failed": failed, "backup": bdir if os.path.isdir(bdir) else "", "http": st}
    finally:
        shutil.rmtree(stage, ignore_errors=True)


# ------------------------------------------------------------------ kurtarma (Mesh Fail-Safe ile aynı seçenekler)
FS_MODE = "agfo_failsafe_recovery_mode"
FS_DECISION = "agfo_failsafe_last_decision"
FS_LAST = "agfo_failsafe_last_plugin"
FS_BACKUP = "agfo_failsafe_plugins_backup"
PLUGIN_FILE_RE = re.compile(r"^[A-Za-z0-9._-]+(/[A-Za-z0-9._-]+\.php)?$")


def _wpr(s, *args, timeout=60):
    """wp-cli without loading plugins/theme: works while the site is down."""
    return wp_cli(s, "--skip-plugins", "--skip-themes", *args, timeout=timeout)


def _wpr_json(s, *args, default=None):
    r = _wpr(s, *args, "--format=json")
    if r is None or r.returncode != 0:
        return default
    try:
        return json.loads(r.stdout.decode("utf-8", "replace") or "null")
    except ValueError:
        return default


def _opt(s, name, default=None):
    v = _wpr_json(s, "option", "get", name, default=default)
    return default if v in (None, "", False) else v


def _opts(s, *names):
    """2.15.0: several options with one PHP start (wp-cli needs a start for each). Falls back to wp-cli."""
    code = ("$o=array();foreach(%s as $n){$o[$n]=get_option($n,null);}"
            "echo \"\\n@@AGFO@@\".json_encode($o,JSON_INVALID_UTF8_SUBSTITUTE|JSON_PARTIAL_OUTPUT_ON_ERROR);"
            % ("array(" + ",".join("'%s'" % n for n in names) + ")"))
    out = wp_php(s, code, timeout=30)
    if out and "@@AGFO@@" in out:
        try:
            got = json.loads(out.rsplit("@@AGFO@@", 1)[1])
            return {n: (None if got.get(n) in ("", False) else got.get(n)) for n in names}
        except (ValueError, AttributeError):
            pass
    return {n: _opt(s, n, None) for n in names}


def _active(s):
    v = _opt(s, "active_plugins", [])
    return list(v.values()) if isinstance(v, dict) else list(v or [])


def _inactive(s, active):
    """Installed but not active plugins as "folder/main.php"."""
    base = os.path.join(s["root"], "wp-content", "plugins")
    out = []
    for slug in sorted(os.listdir(base)) if os.path.isdir(base) else []:
        p = os.path.join(base, slug)
        if not os.path.isdir(p) or os.path.islink(p):
            continue
        for f in sorted(os.listdir(p)):
            full = slug + "/" + f
            if f.endswith(".php") and PLUGIN_FILE_RE.match(full) and read_header(os.path.join(p, f), {"Plugin Name": "name"}).get("name"):
                if full not in active:
                    out.append(full)
                break
    return out


def _set_active(s, plugins):
    r = _wpr(s, "option", "update", "active_plugins", json.dumps(sorted(dict.fromkeys(plugins))), "--format=json")
    if r is None or r.returncode != 0:
        raise RuntimeError("active_plugins yazılamadı")


def _tail(path, lines=40):
    try:
        with open(path, "rb") as fh:
            size = os.path.getsize(path)
            fh.seek(max(0, size - 128 * 1024))
            return fh.read().decode("utf-8", "replace").splitlines()[-lines:]
    except OSError:
        return []


EARLY_LOADERS = ("agfo-mesh-failsafe-loader.php", "agfo-failsafe-recovery.php", "failsafe.php", "fail-safe.php", "safe.php")


def early_loader(content):
    """Crash guard that WordPress loads before the plugins (mu-plugin), or ""."""
    return next((f for f in EARLY_LOADERS if os.path.isfile(os.path.join(content, "mu-plugins", f))), "")


def _rec_light(domain, s, probe=None, opts=None):
    st, ms, fatal = probe or http_probe(domain)
    opts = opts or _opts(s, FS_MODE, FS_BACKUP)
    mode = opts[FS_MODE]
    n, last = recent_fatals(domain)
    content = os.path.join(s["root"], "wp-content")
    return {"domain": domain, "http": st, "ms": ms, "fatal_page": fatal, "fatals24": n, "last_fatal": last,
            "mode": mode if isinstance(mode, dict) else None,
            "failsafe": os.path.isdir(os.path.join(content, "plugins", "agfo-update-mesh")) or os.path.isdir(os.path.join(content, "plugins", "agfo-failsafe-recovery")),
            "loader": early_loader(content),
            "backup": bool(opts[FS_BACKUP])}


def act_rec_sites(req):
    from concurrent.futures import ThreadPoolExecutor
    sites = discover_sites()
    with ThreadPoolExecutor(max_workers=6) as ex:
        rows = list(ex.map(lambda kv: _rec_light(*kv), sorted(sites.items())))
    return {"ok": True, "sites": rows}


def act_rec_status(req):
    domain, s = site_of(req.get("site"))
    opts = _opts(s, FS_MODE, FS_BACKUP, FS_DECISION, FS_LAST, "active_plugins", "stylesheet")
    # "probe": false = only the lists and logs, without waiting for the home page.
    row = _rec_light(domain, s, (0, 0, False) if req.get("probe") is False else None, opts)
    if req.get("probe") is False:
        for k in ("http", "ms", "fatal_page"):
            row.pop(k)
    content = os.path.join(s["root"], "wp-content")
    dec = opts[FS_DECISION] or {}
    active = opts["active_plugins"] or []
    active = list(active.values()) if isinstance(active, dict) else list(active)
    row.update({
        "active": active,
        "inactive": _inactive(s, active),
        "theme": opts["stylesheet"] or "",
        "decision": {"time": dec.get("time"), "error": dec.get("error"), "best": dec.get("best"), "candidates": (dec.get("candidates") or [])[:8]} if isinstance(dec, dict) else {},
        "last_plugin": opts[FS_LAST],
        "log": _tail(os.path.join(content, "failsafe-recovery.log"), 30),
        "debug": [l for l in _tail(os.path.join(content, "debug.log"), 400) if "Fatal" in l][-15:],
    })
    return dict(ok=True, **row)


def act_rec_action(req):
    domain, s = site_of(req.get("site"))
    op = str(req.get("op") or "")
    target = str(req.get("plugin") or "")
    active = _active(s)
    done = []
    now_ = int(time.time())

    def mode(kind, plugin=""):
        _wpr(s, "option", "update", FS_MODE, json.dumps({"time": now_, "type": kind, "plugin": plugin, "error": None, "by": "wp-control-center"}), "--format=json")

    if op in ("deactivate", "activate"):
        if not PLUGIN_FILE_RE.match(target):
            raise ValueError("Geçersiz eklenti")
        full = target if target.endswith(".php") else next((p for p in active if p.split("/")[0] == target), "")
        if op == "deactivate":
            if not full or full not in active:
                raise ValueError("Eklenti etkin değil")
            _set_active(s, [p for p in active if p != full]); done.append("kapatıldı: " + full)
            mode("plugin_disabled", full)
        else:
            if not full.endswith(".php"):
                cand = os.path.join(s["root"], "wp-content", "plugins", target)
                files = [f for f in os.listdir(cand) if f.endswith(".php")] if os.path.isdir(cand) else []
                main = next((f for f in files if read_header(os.path.join(cand, f), {"Plugin Name": "name"}).get("name")), None)
                if not main:
                    raise ValueError("Eklenti bulunamadı")
                full = target + "/" + main
            if not os.path.isfile(os.path.join(s["root"], "wp-content", "plugins", full)):
                raise ValueError("Eklenti bulunamadı")
            st0 = http_probe(domain)
            _set_active(s, active + [full])
            purge_cache(domain, s["user"])
            st1 = http_probe(domain)
            if (st1[2] or st1[0] >= 500 or not st1[0]) and not (st0[2] or st0[0] >= 500 or not st0[0]):
                _set_active(s, active)
                purge_cache(domain, s["user"])
                raise ValueError("Site hata verdi (HTTP %s), eklenti yeniden kapatıldı" % st1[0])
            done.append("açıldı: " + full)
    elif op == "disable_suspects":
        dec = _opt(s, FS_DECISION, {}) or {}
        ids = [c.get("id") for c in ([dec.get("best")] if dec.get("best") else []) + (dec.get("candidates") or []) if c and c.get("type") == "plugin"]
        hit = [p for p in active if p in ids]
        if not hit:
            raise ValueError("Etkin şüpheli eklenti yok")
        _set_active(s, [p for p in active if p not in hit]); done += ["kapatıldı: " + p for p in hit]
        mode("suspects_disabled", ",".join(hit))
    elif op == "disable_last":
        last = _opt(s, FS_LAST, {}) or {}
        p = last.get("plugin") if isinstance(last, dict) else ""
        if not p or p not in active:
            raise ValueError("Son etkinleştirilen eklenti etkin değil")
        _set_active(s, [x for x in active if x != p]); done.append("kapatıldı: " + p)
        mode("last_plugin_disabled", p)
    elif op == "disable_all":
        if not active:
            raise ValueError("Etkin eklenti yok")
        r = _wpr(s, "option", "update", FS_BACKUP, json.dumps(active), "--format=json")
        if r is None or r.returncode != 0:
            raise RuntimeError("eklenti listesi yedeklenemedi")
        _set_active(s, []); done.append("%d eklenti kapatıldı (liste yedeklendi)" % len(active))
        mode("all_plugins_disabled")
    elif op == "restore_all":
        back = _opt(s, FS_BACKUP, []) or []
        if not back:
            raise ValueError("Eklenti yedeği yok")
        _set_active(s, list(back) + active); done.append("%d eklenti geri açıldı" % len(back))
        _wpr(s, "option", "delete", FS_BACKUP)
    elif op == "theme_default":
        tdir = os.path.join(s["root"], "wp-content", "themes")
        defaults = sorted([t for t in os.listdir(tdir) if t.startswith("twenty") and os.path.isfile(os.path.join(tdir, t, "style.css"))], reverse=True)
        if not defaults:
            raise ValueError("Varsayılan tema kurulu değil")
        for k in ("template", "stylesheet"):
            _wpr(s, "option", "update", k, defaults[0])
        done.append("tema: " + defaults[0])
        mode("theme_switched", defaults[0])
    elif op == "install_loader":
        have = early_loader(os.path.join(s["root"], "wp-content"))
        if have:
            raise ValueError("Çökme koruması zaten var: " + have)
        joined = act_mesh_join({"site": domain})
        if not early_loader(os.path.join(s["root"], "wp-content")):
            raise RuntimeError("; ".join(x for x in joined.get("log") or [] if "kurulamadı" in x) or "Çökme koruması kurulamadı")
        done.append("çökme koruması kuruldu")
    elif op == "clear_mode":
        _wpr(s, "option", "delete", FS_MODE); done.append("kurtarma modu temizlendi")
    else:
        raise ValueError("Bilinmeyen işlem")
    with open(os.path.join(s["root"], "wp-content", "failsafe-recovery.log"), "a") as fh:
        fh.write("[%s] WP Control Center: %s\n" % (time.strftime("%Y-%m-%d %H:%M:%S"), "; ".join(done)))
    purge_cache(domain, s["user"])
    st, ms, fatal = http_probe(domain)
    return {"ok": True, "done": done, "http": st, "ms": ms, "fatal_page": fatal, "row": _rec_light(domain, s, (st, ms, fatal))}

# ------------------------------------------------------------------ 2.5.0: Mesh + Fail-Safe kurulumu
MESH = "agfo-update-mesh"
MESH_OPT = "agfo_um_settings"
MESH_FS = "includes/class-agfo-update-mesh-failsafe.php"


def _mesh_info(s):
    """Version of the Mesh plugin on disk, whether it is active, whether it holds a network key. The key is never returned."""
    pdir = os.path.join(s["root"], "wp-content", "plugins", MESH)
    _, h = item_main("plugin", pdir) if os.path.isdir(pdir) else (None, {})
    r = _wpr(s, "eval", 'echo json_encode(array("key"=>strlen((string)((array)get_option("%s",array()))["network_key"] ?? ""),'
                        '"active"=>in_array("%s/%s.php",(array)get_option("active_plugins",array()),true)));' % (MESH_OPT, MESH, MESH))
    try:
        st = json.loads(r.stdout.decode("utf-8", "replace").strip().splitlines()[-1]) if r is not None and r.returncode == 0 else {}
    except (ValueError, IndexError):
        st = {}
    loader = os.path.isfile(os.path.join(s["root"], "wp-content", "mu-plugins", "agfo-mesh-failsafe-loader.php"))
    return {"version": (h or {}).get("version", ""), "active": bool(st.get("active")), "joined": st.get("key") == 64, "loader": loader}


def act_mesh_state(req):
    domain, s = site_of(req.get("site"))
    return dict(_mesh_info(s), ok=True, site=domain)


def _mesh_ref(exclude):
    """A site on this server that is already in the Mesh network (agfo.app first)."""
    for d, s in sorted(discover_sites().items(), key=lambda kv: (kv[0] != "agfo.app", kv[0])):
        if d != exclude and s["user"] and os.path.isdir(os.path.join(s["root"], "wp-content", "plugins", MESH)) and _mesh_info(s)["joined"]:
            return d, s
    return None, None


def act_mesh_join(req):
    """Join a site to the Mesh network: copy hub/key/trusted list from a member on this server (server side only),
    activate the plugin, enable Fail-Safe and install its mu-plugin loader."""
    domain, s = site_of(req.get("site"))
    if not s["user"]:
        raise ValueError("site owner unknown")
    content = os.path.join(s["root"], "wp-content")
    if not os.path.isfile(os.path.join(content, "plugins", MESH, MESH + ".php")):
        raise ValueError("Mesh eklentisi sitede yok")
    log = []
    st0 = http_probe(domain)
    info = _mesh_info(s)
    if info["joined"]:
        log.append("Mesh ağ ayarları zaten var")
    else:
        ref, rs = _mesh_ref(domain)
        if not ref:
            raise ValueError("bu sunucuda Mesh ağına bağlı başka site yok")
        r = _wpr(rs, "option", "get", MESH_OPT, "--format=json")
        try:
            src = json.loads(r.stdout.decode("utf-8", "replace")) if r is not None and r.returncode == 0 else None
        except ValueError:
            src = None
        if not isinstance(src, dict) or len(str(src.get("network_key") or "")) != 64:
            raise ValueError("örnek sitenin Mesh ayarları okunamadı")
        cfg = {"hub_url": src.get("hub_url") or "https://agfo.app", "network_key": src["network_key"],
               "trusted_sites": src.get("trusted_sites") or {}, "auto_updates": 0, "sync_interval": int(src.get("sync_interval") or 30),
               "prune_guard": 1}
        src = None
        tmp = os.path.join(content, ".agfo-mesh-%s.json" % hashlib.sha1(os.urandom(8)).hexdigest()[:10])
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        try:
            with os.fdopen(fd, "w") as fh:
                json.dump(cfg, fh)
            os.chown(tmp, pwd.getpwnam(s["user"]).pw_uid, -1)
            w = _wpr(s, "eval", 'update_option("%s", json_decode(file_get_contents(%s), true), false); echo "ok";' % (MESH_OPT, json.dumps(tmp)))
        finally:
            cfg = None
            try:
                os.remove(tmp)
            except OSError:
                pass
        if w is None or w.returncode != 0 or b"ok" not in w.stdout:
            raise ValueError("Mesh ağ ayarları yazılamadı")
        log.append("Mesh ağ ayarları %s sitesinden alındı" % ref)
    if not info["active"]:
        r = wp_cli(s, "plugin", "activate", MESH, timeout=120)
        stt, _, fatal = http_probe(domain)
        if r is None or r.returncode != 0 or fatal or (stt >= 500 and st0[0] < 500):
            wp_cli(s, "plugin", "deactivate", MESH)
            raise ValueError("Mesh etkinleştirilemedi, kapatıldı")
        log.append("Mesh etkin (%s)" % _mesh_info(s)["version"])
    _wpr(s, "option", "update", "agfo_um_failsafe_enabled", "1")
    r = _wpr(s, "eval", 'require_once WP_PLUGIN_DIR . "/%s/%s"; $r = AGFO_Update_Mesh_Failsafe::instance()->install_loader();'
                        ' echo is_wp_error($r) ? "ERR " . $r->get_error_message() : "ok";' % (MESH, MESH_FS))
    out = r.stdout.decode("utf-8", "replace").strip() if r is not None else ""
    if r is None or r.returncode != 0 or not out.endswith("ok"):
        log.append("Fail-Safe yükleyicisi kurulamadı: %s" % (out[-160:] or "wp-cli hatası"))
    else:
        log.append("Fail-Safe etkin, yükleyici kuruldu")
    purge_cache(domain, s["user"])
    stt, ms, fatal = http_probe(domain)
    if fatal or (stt >= 500 and st0[0] < 500):
        wp_cli(s, "plugin", "deactivate", MESH)
        loader = os.path.join(content, "mu-plugins", "agfo-mesh-failsafe-loader.php")
        if os.path.isfile(loader):
            os.remove(loader)
        raise ValueError("Mesh sonrası site hata verdi; Mesh kapatıldı")
    log.append("site: HTTP %s, %d ms" % (stt, ms))
    return dict(_mesh_info(s), ok=True, site=domain, log=log, http=stt)


def act_mesh_trust(req):
    """On the hub site (agfo.app) add a Mesh member to the trusted list if it is missing."""
    hub, hs = site_of(req.get("hub") or "agfo.app")
    host = str(req.get("host") or "").lower()
    if not DOMAIN_RE.match(host) or "." not in host:
        raise ValueError("invalid host")
    entry = {"host": host, "url": "https://" + host, "label": host, "role": "sender_receiver", "enabled": 1,
             "auto_update": 0, "can_push": 0, "can_admin": 0}
    r = _wpr(hs, "eval", '$o = get_option("%s"); if (!is_array($o) || empty($o["network_key"])) { echo "nohub"; return; }'
                         ' $e = json_decode(%s, true); if (isset($o["trusted_sites"][$e["host"]])) { echo "exists"; return; }'
                         ' $o["trusted_sites"][$e["host"]] = $e; update_option("%s", $o, false); echo "added";'
                         % (MESH_OPT, json.dumps(json.dumps(entry)), MESH_OPT))
    out = r.stdout.decode("utf-8", "replace").strip() if r is not None else ""
    if out not in ("added", "exists"):
        raise ValueError("hub güncellenemedi (%s)" % (out[-80:] or "wp-cli hatası"))
    return {"ok": True, "hub": hub, "host": host, "result": out}


# 2.12.0: Mesh installs new versions by itself when the hub flags a site. The flag lives on the hub (agfo.app) and is copied
# to each site as a policy; both are written so nothing is installed in between.
MESH_AUTO_PHP = '''
$op = "__OP__"; $hub = __HUB__;
$o = get_option("agfo_um_settings"); $o = is_array($o) ? $o : array(); $p = get_option("agfo_um_policy"); $p = is_array($p) ? $p : array();
$t = isset($o["trusted_sites"]) && is_array($o["trusted_sites"]) ? $o["trusted_sites"] : array();
if ($hub && $op !== "get") {
    $prev = array_keys(array_filter($t, function ($r) { return !empty($r["auto_update"]); }));
    if ($op === "off" && $prev) { update_option("agfo_um_auto_prev", $prev, false); }
    $want = $op === "on" ? (array) get_option("agfo_um_auto_prev", array()) : array();
    foreach ($t as $h => $r) { $t[$h]["auto_update"] = in_array($h, $want, true) ? 1 : 0; }
    $o["trusted_sites"] = $t;
}
if ($op === "off" || ($hub && $op === "on")) { $o["auto_updates"] = $op === "on" ? 1 : 0; update_option("agfo_um_settings", $o, false); }
if ($op === "off") {
    if (!empty($p["auto_updates"])) { $p["auto_updates"] = false; update_option("agfo_um_policy", $p, false); }
    $w = (array) get_site_option("auto_update_plugins", array());
    $keep = array_values(array_filter($w, function ($f) { return !preg_match("/^(agfo|cmx)/", (string) $f); }));
    if (count($keep) !== count($w)) { update_site_option("auto_update_plugins", $keep); }
}
$n = count(array_filter($t, function ($r) { return !empty($r["auto_update"]); }));
echo "AGFOAUTO" . ($hub ? ($n || !empty($o["auto_updates"]) ? 1 : 0) : (!empty($p["auto_updates"]) ? 1 : 0));
'''


def act_mesh_auto(req):
    op = str(req.get("op") or "get")
    if op not in ("get", "on", "off"):
        raise ValueError("Bilinmeyen işlem")
    rows = []
    for d, s in sorted(discover_sites().items(), key=lambda kv: (kv[0] != "agfo.app", kv[0])):
        if not s["user"] or not os.path.isdir(os.path.join(s["root"], "wp-content", "plugins", MESH)):
            continue
        r = _wpr(s, "eval", MESH_AUTO_PHP.replace("__OP__", op).replace("__HUB__", "true" if d == "agfo.app" else "false"))
        m = re.search(r"AGFOAUTO([01])", r.stdout.decode("utf-8", "replace")) if r is not None else None
        rows.append({"site": d, "on": m.group(1) == "1" if m else None})
    return {"ok": True, "sites": rows}


# 2.13.0: a licensed plugin gets its new versions from its own vendor, so the licensed site itself is asked. The package
# address carries the licence and never leaves this function.
PRO_PHP = '''
$slug = __SLUG__; $want = "__OP__" === "pack";
if (!function_exists("wp_clean_plugins_cache")) { require_once ABSPATH . "wp-admin/includes/plugin.php"; }
wp_clean_plugins_cache(true); wp_update_plugins();
$t = get_site_transient("update_plugins"); $o = array("version" => "", "pkg" => false);
foreach (array("no_update", "response") as $k) {
    foreach ((array) ($t->$k ?? array()) as $f => $r) {
        if (strpos($f, $slug . "/") !== 0) { continue; }
        $r = (object) $r; $o["version"] = (string) ($r->new_version ?? ""); $url = (string) ($r->package ?? "");
        $o["pkg"] = $k === "response" && strpos($url, "https://") === 0;
    }
}
if ($want) {
    if (!$o["pkg"]) { $o["error"] = "Lisanslı site yeni sürümü vermiyor"; }
    else {
        require_once ABSPATH . "wp-admin/includes/file.php";
        $z = download_url($url, 120);
        if (is_wp_error($z)) { $o["error"] = "İndirilemedi: " . $z->get_error_code(); } else { $o["zip"] = base64_encode(file_get_contents($z)); @unlink($z); }
    }
}
echo "\nAGFOPRO" . base64_encode(json_encode($o)) . "\n";
'''


def act_pro(req):
    domain, s = site_of(req.get("site"))
    slug, op = str(req.get("slug") or ""), str(req.get("op") or "check")
    if not SLUG_RE.match(slug) or op not in ("check", "pack") or not s["user"]:
        raise ValueError("geçersiz istek")
    r = wp_cli(s, "--context=admin", "--skip-themes", "eval", PRO_PHP.replace("__SLUG__", json.dumps(slug)).replace("__OP__", op), timeout=240)
    m = re.findall(r"^AGFOPRO([A-Za-z0-9+/=]+)$", r.stdout.decode("utf-8", "replace"), re.M) if r is not None else []
    if not m:
        raise RuntimeError("Site yanıt vermedi")
    res = json.loads(base64.b64decode(m[-1]))
    if res.get("error"):
        raise ValueError(res["error"])
    return dict(res, ok=True, site=domain)


# ------------------------------------------------------------------ 2.6.0: yonetici korumasi (AGFO-TSL mu-plugin)
GUARD_FILE = "agfo-tsl.php"
GUARD_OFF = ".agfo-tsl-off"
GUARD_LOG = "agfo-tsl.log"


def _guard_row(domain, s):
    content = os.path.join(s["root"], "wp-content")
    path = os.path.join(content, "mu-plugins", GUARD_FILE)
    row = {"domain": domain, "installed": os.path.isfile(path), "version": "", "hash": "",
           "off": os.path.exists(os.path.join(content, GUARD_OFF)), "loader": early_loader(content), "log": []}
    if row["installed"]:
        with open(path, "rb") as fh:
            row["hash"] = hashlib.sha256(fh.read(1024 * 1024)).hexdigest()
        row["version"] = read_header(path, {"Version": "version"}).get("version", "")
        row["log"] = _tail(os.path.join(content, GUARD_LOG), 8)
    return row


def act_guard_state(req):
    want = str(req.get("site") or "")
    items = [site_of(want)] if want else sorted(discover_sites().items())
    return {"ok": True, "sites": [_guard_row(d, s) for d, s in items]}


def _as_user(s, script, args=(), data=None):
    """File work inside a site runs as the site's own user: root never follows a path the site controls."""
    if not s.get("user") or s["user"] == "root":
        raise RuntimeError("site kullanicisi bulunamadi")
    r = subprocess.run(["sudo", "-u", s["user"], "sh", "-c", "umask 022; " + script, "sh"] + list(args),
                       input=data or b"", capture_output=True, timeout=30)
    if r.returncode != 0:
        raise RuntimeError(r.stderr.decode("utf-8", "replace")[-200:] or "dosya islemi basarisiz")


def act_guard_set(req):
    domain, s = site_of(req.get("site"))
    op = str(req.get("op") or "")
    content = os.path.join(s["root"], "wp-content")
    path = os.path.join(content, "mu-plugins", GUARD_FILE)
    flag = os.path.join(content, GUARD_OFF)
    before = http_probe(domain)
    old = None
    if os.path.isfile(path):
        with open(path, "rb") as fh:
            old = fh.read(1024 * 1024)
    write = lambda data: _as_user(s, 'mkdir -p "$(dirname "$1")" && cat > "$1.new" && chmod 644 "$1.new" && mv -f "$1.new" "$1"', [path], data)
    if op == "install":
        data = sys.stdin.buffer.read(1024 * 1024)
        if not data.startswith(b"<?php") or b"AGFO-TSL" not in data[:400]:
            raise ValueError("Koruma dosyasi gecersiz")
        php = next((c for c in PHP_CANDIDATES if os.path.isfile(c)), None)
        if not php:
            raise RuntimeError("PHP bulunamadi")
        if subprocess.run([php, "-l"], input=data, capture_output=True, timeout=30).returncode != 0:
            raise ValueError("Koruma dosyasinda PHP hatasi")
        write(data)
        _as_user(s, 'rm -f "$1"', [flag])
    elif op == "enable":
        if old is None:
            raise ValueError("Koruma kurulu degil")
        _as_user(s, 'rm -f "$1"', [flag])
    elif op == "disable":
        if old is None:
            raise ValueError("Koruma kurulu degil")
        _as_user(s, ': > "$1"', [flag])
    elif op == "remove":
        _as_user(s, 'rm -f "$1" "$2"', [path, flag])
    else:
        raise ValueError("Bilinmeyen islem")
    time.sleep(1)
    after = http_probe(domain)
    if op == "install" and (after[2] or after[0] >= 500 or not after[0]) and not (before[2] or before[0] >= 500 or not before[0]):
        if old is not None:
            write(old)
        else:
            _as_user(s, 'rm -f "$1"', [path])
        return {"ok": False, "error": "site hata verdi (HTTP %s), geri alindi" % after[0], "rolled_back": True}
    return {"ok": True, "http": after[0], "row": _guard_row(domain, s)}


# ------------------------------------------------------------------ 2.10.0: AGFO Snippet Editor, edited from the panel
SNIP_LOC = ("functions", "header", "footer")
# Runs as the site user in WordPress without plugins or theme, so a snippet never executes while it is being edited
# and a broken site can still be repaired. Storage format is that of AGFO Snippet Editor 2.9.x.
SNIP_PHP = r"""<?php
$P = json_decode(base64_decode('__P__'), true);
$T = 'agfo_snippet';
$out = function ($a) { echo "\nAGFOSNIP" . base64_encode(json_encode($a, JSON_INVALID_UTF8_SUBSTITUTE)) . "\n"; };
$fail = function ($m) use ($out) { $out(array('ok' => false, 'error' => $m)); exit; };
$path = function ($id) { return WP_CONTENT_DIR . '/agfo-snippets/snippet-' . (int) $id . '.php'; };
$build = function ($c) {
    $c = html_entity_decode((string) $c, ENT_QUOTES | ENT_HTML5, 'UTF-8');
    $c = str_replace(array("\r\n", "\r"), "\n", $c);
    $c = trim(preg_replace('/^\xEF\xBB\xBF/', '', $c));
    if (preg_match('/^```(?:php)?\s*(.*?)\s*```$/is', $c, $m)) { $c = trim($m[1]); }
    $c = trim(preg_replace('/^\s*php\s*\n/i', '', $c)) . "\n";
    return preg_match('/^\s*<\?(?:php|=)?\b/i', $c) ? $c : "<?php\n" . $c;
};
$write = function ($id, $text) use ($path) {
    $f = $path($id);
    wp_mkdir_p(dirname($f));
    $tmp = $f . '.' . wp_generate_password(8, false) . '.tmp';
    if (file_put_contents($tmp, $text, LOCK_EX) !== strlen($text) || !rename($tmp, $f)) { @unlink($tmp); return false; }
    return true;
};
$row = function ($p) use ($path) {
    $m = function ($k) use ($p) { return get_post_meta($p->ID, $k, true); };
    return array('id' => (int) $p->ID, 'title' => (string) $p->post_title, 'status' => $p->post_status, 'active' => '1' === (string) $m('_agfo_active'),
        'location' => (string) ($m('_agfo_location') ?: 'functions'), 'priority' => (int) ($m('_agfo_priority') ?: 10),
        'error' => (string) $m('_agfo_last_error'), 'type' => (string) ($m('_agfo_pro_type') ?: 'php'), 'locked' => '1' === (string) $m('_agfo_sn_locked'),
        'modified' => (string) ($p->post_modified_gmt > '1' ? $p->post_modified_gmt : get_gmt_from_date($p->post_modified)), 'size' => strlen((string) $p->post_content), 'file' => is_file($path($p->ID)));
};
$load = function ($id) use ($T, $fail) {
    $p = get_post((int) $id);
    if (!$p || $p->post_type !== $T || in_array($p->post_status, array('trash', 'auto-draft'), true)) { $fail('Snippet bulunamadı'); }
    return $p;
};
$put = function ($id, $d) use ($T) {
    kses_remove_filters();
    $a = array('post_type' => $T, 'post_status' => $d['status'], 'post_title' => $d['title'], 'post_content' => $d['code']);
    if ($id) { $a['ID'] = (int) $id; } else {
        $u = get_users(array('role' => 'administrator', 'number' => 1, 'fields' => 'ID', 'orderby' => 'ID'));
        $a['post_author'] = $u ? (int) $u[0] : 0;
    }
    $r = $id ? wp_update_post(wp_slash($a), true) : wp_insert_post(wp_slash($a), true);
    if (is_wp_error($r)) { return $r; }
    clean_post_cache($r);
    if ((string) get_post($r)->post_content !== (string) $d['code']) {
        global $wpdb;
        $wpdb->update($wpdb->posts, array('post_content' => $d['code']), array('ID' => $r));
        clean_post_cache($r);
        if ((string) get_post($r)->post_content !== (string) $d['code']) { return new WP_Error('code', 'Kod eksiksiz kaydedilemedi'); }
    }
    update_post_meta($r, '_agfo_active', $d['active'] ? '1' : '0');
    update_post_meta($r, '_agfo_location', $d['location']);
    update_post_meta($r, '_agfo_priority', (int) $d['priority']);
    return (int) $r;
};
$op = $P['op'];
if ($op === 'list') {
    $rows = array();
    foreach (get_posts(array('post_type' => $T, 'post_status' => array('publish', 'draft', 'private', 'pending', 'future'), 'numberposts' => 500, 'orderby' => 'title', 'order' => 'ASC', 'suppress_filters' => true)) as $p) { $rows[] = $row($p); }
    $out(array('ok' => true, 'rows' => $rows, 'safe_mode' => (bool) get_option('agfo_sn_pro_safe_mode')));
} elseif ($op === 'get') {
    $p = $load($P['id']);
    $h = array();
    foreach ((array) get_post_meta($p->ID, '_agfo_sn_history', true) as $x) {
        if (is_array($x) && isset($x['code'])) { $h[] = array('time' => (int) ($x['time'] ?? 0), 'title' => (string) ($x['title'] ?? ''), 'code' => (string) $x['code']); }
    }
    $out(array('ok' => true, 'history' => $h, 'code' => (string) $p->post_content, 'base' => md5((string) $p->post_content)) + $row($p));
} elseif ($op === 'build') {
    $out(array('ok' => true, 'file' => base64_encode($build($P['code']))));
} elseif ($op === 'save' || $op === 'toggle') {
    $id = (int) ($P['id'] ?? 0);
    $prev = null;
    if ($id) {
        $p = $load($id);
        $r = $row($p);
        if ($r['locked']) { $fail('Snippet kilitli'); }
        if ($r['type'] !== 'php') { $fail('Yalnız PHP snippet düzenlenir'); }
        if ($op === 'save' && !hash_equals(md5((string) $p->post_content), (string) ($P['base'] ?? ''))) { $fail('Kod siz açtıktan sonra değişmiş. Sayfayı yenileyin.'); }
        $f = $path($id);
        $prev = array('title' => $p->post_title, 'code' => $p->post_content, 'status' => $p->post_status, 'active' => $r['active'], 'location' => $r['location'],
            'priority' => $r['priority'], 'error' => $r['error'], 'file' => is_file($f) ? base64_encode(file_get_contents($f)) : null, 'history' => get_post_meta($id, '_agfo_sn_history', true));
        if ($op === 'toggle') { $P = array('title' => $p->post_title, 'code' => $p->post_content, 'location' => $r['location'], 'priority' => $r['priority']) + $P; }
        elseif (trim($p->post_content) !== '' && ($p->post_content !== $P['code'] || $p->post_title !== $P['title'])) {
            $h = is_array($prev['history']) ? $prev['history'] : array();
            array_unshift($h, array('time' => time(), 'title' => $p->post_title, 'code' => $p->post_content, 'active' => $r['active'] ? '1' : '0', 'location' => $r['location'], 'priority' => $r['priority'], 'error' => $r['error']));
            update_post_meta($id, '_agfo_sn_history', wp_slash(array_slice($h, 0, 5)));
        }
    } elseif ($op === 'toggle') { $fail('Snippet bulunamadı'); }
    $new = $put($id, array('status' => 'publish', 'title' => $P['title'], 'code' => $P['code'], 'active' => !empty($P['active']), 'location' => $P['location'], 'priority' => $P['priority']));
    if (is_wp_error($new)) { $fail($new->get_error_message()); }
    delete_post_meta($new, '_agfo_last_error');
    $done = $write($new, $build($P['code']));
    delete_option('agfo_sn_manifest');
    $out(array('ok' => $done, 'error' => $done ? '' : 'Snippet dosyası yazılamadı', 'id' => $new, 'prev' => $prev, 'base' => md5((string) get_post($new)->post_content)));
} elseif ($op === 'undo') {
    $id = (int) $P['id'];
    $v = $P['prev'];
    if ($v) {
        $r = $put($id, $v);
        if ($v['file'] !== null) { $write($id, base64_decode($v['file'])); } else { @unlink($path($id)); }
        if (is_array($v['history'])) { update_post_meta($id, '_agfo_sn_history', wp_slash($v['history'])); } else { delete_post_meta($id, '_agfo_sn_history'); }
        if ($v['error'] !== '') { update_post_meta($id, '_agfo_last_error', wp_slash($v['error'])); } else { delete_post_meta($id, '_agfo_last_error'); }
    } else { $r = update_post_meta($id, '_agfo_active', '0'); }
    delete_option('agfo_sn_manifest');
    $out(array('ok' => !is_wp_error($r)));
} elseif ($op === 'trash') {
    $p = $load($P['id']);
    if ($row($p)['locked']) { $fail('Snippet kilitli'); }
    update_post_meta($p->ID, '_agfo_active', '0');
    $r = wp_trash_post($p->ID);
    delete_option('agfo_sn_manifest');
    $out(array('ok' => (bool) $r, 'error' => $r ? '' : 'Silinemedi'));
}
"""


def _snip(s, **p):
    php = next((c for c in PHP_CANDIDATES if os.path.isfile(c)), None)
    if not php or not os.path.isfile("/usr/bin/wp") or not s.get("user") or s["user"] == "root":
        raise RuntimeError("wp-cli ya da site kullanıcısı yok")
    code = SNIP_PHP.replace("__P__", base64.b64encode(json.dumps(p).encode()).decode())
    r = subprocess.run(["sudo", "-u", s["user"], php, "/usr/bin/wp", "--skip-plugins", "--skip-themes", "--path=" + s["root"], "eval-file", "-"],
                       input=code.encode(), capture_output=True, timeout=90)
    m = re.findall(r"^AGFOSNIP([A-Za-z0-9+/=]+)$", r.stdout.decode("utf-8", "replace"), re.M)
    if not m:
        raise RuntimeError("Site yanıt vermedi: " + (r.stderr.decode("utf-8", "replace").strip()[-200:] or "kod %s" % r.returncode))
    res = json.loads(base64.b64decode(m[-1]))
    if not res.get("ok"):
        raise ValueError(res.get("error") or "Olmadı")
    return res


def _snip_lint(s, domain, text):
    v = php_version(domain).replace(".", "")
    php = next((c for c in ("/usr/local/lsws/lsphp%s/bin/php" % v,) + PHP_CANDIDATES if os.path.isfile(c)), None)
    r = subprocess.run(["sudo", "-u", s["user"], php, "-d", "display_errors=1", "-d", "log_errors=0", "-l"], input=text, capture_output=True, timeout=30)
    if r.returncode != 0:
        msg = next((x for x in (r.stdout + r.stderr).decode("utf-8", "replace").splitlines() if " on line " in x), "PHP hatası")
        raise ValueError(re.sub(r" in (Standard input code|php://stdin|-) on line ", ", satır ", msg)[:300])


def _snip_probe(domain):
    rows = []
    for u in ("/?agfo_sn=%d" % int(time.time()), "/wp-login.php"):
        st, body = http_status("https://%s%s" % (domain, u))
        rows.append({"http": st, "bad": st == 0 or st >= 500 or any(m in body for m in FATAL_MARKERS), "len": len(body)})
    return rows


def _snip_broken(before, after):
    for b, a in zip(before, after):
        if a["bad"] and not b["bad"]:
            return "Site hata verdi (HTTP %s)" % a["http"]
        if b["http"] == a["http"] == 200 and b["len"] > 2000 and a["len"] < 200:
            return "Sayfa boş geldi"
    return ""


def act_snip(req):
    domain, s = site_of(req.get("site"))
    op = str(req.get("op") or "")
    if op == "list":
        res = _snip(s, op="list")
        act = _opts(s, "active_plugins")["active_plugins"] or []
        res["engine"] = any(p.split("/")[0] == "agfo-snippet-editor" for p in (act.values() if isinstance(act, dict) else act))
        return res
    sid = int(req.get("id") or 0)
    if op == "get":
        return _snip(s, op="get", id=sid)
    if op == "trash":
        res = _snip(s, op="trash", id=sid)
        purge_cache(domain, s["user"])
        return res
    if op not in ("save", "toggle"):
        raise ValueError("Bilinmeyen işlem")
    p = {"op": op, "id": sid, "active": bool(req.get("active"))}
    if op == "save":
        d = json.loads(sys.stdin.buffer.read(4 * 1024 * 1024).decode("utf-8"))
        p.update(title=str(d.get("title") or "").strip()[:200], code=str(d.get("code") or ""), base=str(d.get("base") or ""),
                 location=d.get("location"), priority=max(1, min(999, int(d.get("priority") or 10))))
        if not p["title"] or not p["code"].strip():
            raise ValueError("Ad ve kod gerekli")
        if p["location"] not in SNIP_LOC:
            raise ValueError("Yer geçersiz")
        code = p["code"]
    else:
        code = _snip(s, op="get", id=sid)["code"]
    if p["active"] or op == "save":
        _snip_lint(s, domain, base64.b64decode(_snip(s, op="build", code=code)["file"]))
    engine = any(x.split("/")[0] == "agfo-snippet-editor" for x in _active(s))
    before = _snip_probe(domain) if engine else []
    res = _snip(s, **p)
    if not engine:
        return {"ok": True, "id": res["id"], "base": res["base"], "engine": False}
    time.sleep(3)  # opcache looks at file times every 2 seconds
    purge_cache(domain, s["user"])
    why = _snip_broken(before, _snip_probe(domain))
    now_ = _snip(s, op="get", id=res["id"])
    if p["active"] and not now_["active"]:
        why = now_["error"] or why or "Site snippet'i durdurdu"
    if why:
        _snip(s, op="undo", id=res["id"], prev=res["prev"])
        time.sleep(3)
        purge_cache(domain, s["user"])
        again = _snip_broken(before, _snip_probe(domain))
        return {"ok": False, "error": "%s. %s%s" % (why[:300].rstrip("."), "Eski hâli geri konuldu." if res["prev"] else "Snippet kapalı olarak kaydedildi.",
                                                  " SİTE HÂLÂ HATALI, Kurtarma ekranına bakın." if again else ""), "id": res["id"], "undone": True,
                "base": p.get("base", "") if res["prev"] else res["base"]}
    return {"ok": True, "id": res["id"], "base": res["base"], "engine": True}


# ------------------------------------------------------------------ 2.19.0: memberships (per person plugin rights)
UYE_FILE = "agfo-uyelik.php"
UYE_ROLE = "agfo_staff"
# WordPress without plugins or theme, as the site user: a plugin fault cannot stop a right from being taken back.
UYE_PHP = r"""<?php
$P = json_decode(base64_decode('__P__'), true);
$out = function ($a) { echo "\nAGFOUYE" . base64_encode(json_encode($a, JSON_INVALID_UTF8_SUBSTITUTE)) . "\n"; };
$fail = function ($m) use ($out) { $out(array('ok' => false, 'error' => $m)); exit; };
$low = function ($a) { return array_values(array_unique(array_map('strtolower', array_map('trim', (array) $a)))); };
$file = WP_CONTENT_DIR . '/agfo-uyelik/kurallar.php';
$rules = is_file($file) ? include $file : array();
if (!is_array($rules)) $rules = array();
$row = function ($u) use (&$rules) {
    return array('id' => $u->ID, 'login' => $u->user_login, 'email' => strtolower($u->user_email), 'name' => $u->display_name, 'roles' => array_values($u->roles),
        'rule' => isset($rules[$u->ID]) ? $rules[$u->ID] : null, 'prev' => get_user_meta($u->ID, '_agfo_uyelik_prev', true) ?: null);
};
$find = function () use ($P, $low) {
    foreach ($low($P['emails']) as $m) { $u = $m !== '' ? get_user_by('email', $m) : false; if ($u) return $u; }
    return false;
};
$save = function () use (&$rules, $file, $fail) {
    $d = dirname($file);
    if (!is_dir($d) && !wp_mkdir_p($d)) $fail('Klasör açılamadı');
    if (!is_file("$d/index.php")) file_put_contents("$d/index.php", "<?php\n// Silence is golden.\n");
    $t = $file . '.new';
    if (file_put_contents($t, "<?php\nif (!defined('ABSPATH')) exit;\nreturn " . var_export($rules, true) . ";\n") === false || !rename($t, $file)) $fail('İzinler yazılamadı');
};
$op = $P['op'];
if ($op === 'state') {
    require_once ABSPATH . 'wp-admin/includes/plugin.php';
    $rows = array(); $seen = array();
    $list = get_users(array('role__in' => array('administrator', 'editor', '__ROLE__')));
    foreach ($low($P['emails']) as $m) { $u = $m !== '' ? get_user_by('email', $m) : false; if ($u) $list[] = $u; }
    foreach ($list as $u) { if (!isset($seen[$u->ID])) { $seen[$u->ID] = 1; $rows[] = $row($u); } }
    $act = (array) get_option('active_plugins', array()); $pl = array();
    foreach (get_plugins() as $f => $h) if (in_array($f, $act, true) && strpos($f, '/')) $pl[] = array('slug' => dirname($f), 'name' => $h['Name']);
    $out(array('ok' => true, 'users' => $rows, 'plugins' => $pl)); exit;
}
$u = $find();
$owners = $low($P['owners']);
$isowner = $u && in_array(strtolower($u->user_email), $owners, true);
if ($isowner) $fail('Bu hesap site sahibidir, kısıtlanmaz');
if ($op === 'set') {
    $new = false;
    if (!$u) {
        if (empty($P['on'])) { $out(array('ok' => true, 'user' => null)); exit; }
        $base = sanitize_user(strtok($P['emails'][0], '@'), true); $login = $base; $n = 1;
        while (username_exists($login)) $login = $base . (++$n);
    }
    if (!empty($P['on'])) {
        $left = 0;
        foreach (get_users(array('role' => 'administrator')) as $a) if ((!$u || $a->ID !== $u->ID) && !isset($rules[$a->ID])) $left++;
        if (!$left) $fail('Sitede başka yönetici kalmıyor');
        if (!get_role('__ROLE__')) add_role('__ROLE__', 'AGFO', array('read' => true));
        if (!$u) {
            $id = wp_insert_user(array('user_login' => $login, 'user_email' => $P['emails'][0], 'display_name' => $P['name'], 'user_pass' => wp_generate_password(32), 'role' => '__ROLE__'));
            if (is_wp_error($id)) $fail($id->get_error_message());
            $u = get_userdata($id); $new = true;
        } elseif (!get_user_meta($u->ID, '_agfo_uyelik_prev', true) && !in_array('__ROLE__', $u->roles, true)) {
            update_user_meta($u->ID, '_agfo_uyelik_prev', array_values($u->roles));
        }
        // The rule is in force before the role changes, so there is no moment with more rights than before.
        $rules[$u->ID] = array('plugins' => array_values($P['plugins']), 'features' => array_values($P['features']), 'until' => (int) $P['until']);
        $save();
        if (!in_array('__ROLE__', $u->roles, true)) $u->add_role('__ROLE__');
        foreach (array('administrator', 'editor') as $r) if (in_array($r, $u->roles, true)) $u->remove_role($r);
    } else {
        // Closed: nothing is given back; Academy and customer roles stay.
        foreach (array('administrator', 'editor', '__ROLE__') as $r) if (in_array($r, $u->roles, true)) $u->remove_role($r);
        if (!$u->roles) $u->set_role('subscriber');
        unset($rules[$u->ID]);
        $save();
        WP_Session_Tokens::get_instance($u->ID)->destroy_all();
    }
    $out(array('ok' => true, 'new' => $new, 'user' => $row(get_userdata($u->ID)))); exit;
}
if (!$u) $fail('Sitede hesabı yok');
if ($op === 'undo') {
    $prev = get_user_meta($u->ID, '_agfo_uyelik_prev', true);
    if (!is_array($prev) || !$prev) $fail('Önceki yetki kayıtlı değil');
    foreach ($prev as $r) if (get_role($r) && !in_array($r, $u->roles, true)) $u->add_role($r);
    $u->remove_role('__ROLE__');
    unset($rules[$u->ID]);
    $save();
    delete_user_meta($u->ID, '_agfo_uyelik_prev');
    $out(array('ok' => true, 'user' => $row(get_userdata($u->ID)))); exit;
}
if ($op === 'link') {
    if (!isset($rules[$u->ID]) || in_array('administrator', $u->roles, true)) $fail('Bu hesap için bağlantı verilmez');
    $k = get_password_reset_key($u);
    if (is_wp_error($k)) $fail($k->get_error_message());
    $out(array('ok' => true, 'url' => network_site_url('wp-login.php?action=rp&key=' . $k . '&login=' . rawurlencode($u->user_login), 'login'))); exit;
}
$fail('Bilinmeyen işlem');
"""


def _uye(s, **p):
    php = next((c for c in PHP_CANDIDATES if os.path.isfile(c)), None)
    if not php or not os.path.isfile("/usr/bin/wp") or not s.get("user") or s["user"] == "root":
        raise RuntimeError("wp-cli ya da site kullanıcısı yok")
    code = UYE_PHP.replace("__P__", base64.b64encode(json.dumps(p).encode()).decode()).replace("__ROLE__", UYE_ROLE)
    r = subprocess.run(["sudo", "-u", s["user"], php, "/usr/bin/wp", "--skip-plugins", "--skip-themes", "--path=" + s["root"], "eval-file", "-"],
                       input=code.encode(), capture_output=True, timeout=90)
    m = re.findall(r"^AGFOUYE([A-Za-z0-9+/=]+)$", r.stdout.decode("utf-8", "replace"), re.M)
    if not m:
        raise RuntimeError("Site yanıt vermedi: " + (r.stderr.decode("utf-8", "replace").strip()[-200:] or "kod %s" % r.returncode))
    res = json.loads(base64.b64decode(m[-1]))
    if not res.get("ok"):
        raise ValueError(res.get("error") or "Olmadı")
    return res


def _uye_path(s):
    return os.path.join(s["root"], "wp-content", "mu-plugins", UYE_FILE)


def _uye_guard(s):
    try:
        with open(_uye_path(s), "rb") as fh:
            return hashlib.sha256(fh.read(1024 * 1024)).hexdigest()
    except OSError:
        return ""


def _uye_state(domain, s, emails):
    r = _uye(s, op="state", emails=emails)
    for p in r["plugins"]:
        d = os.path.join(s["root"], "wp-content", "plugins", p["slug"])
        g = subprocess.run(["grep", "-rlE", "-m1", "--include=*.php", r"add_(menu|submenu|management|options)_page *\(", d], capture_output=True, timeout=60)
        p["screen"] = bool(g.stdout.strip())
    return {"domain": domain, "users": r["users"], "plugins": r["plugins"], "guard": _uye_guard(s)}


def act_uye(req):
    op = str(req.get("op") or "")
    emails = [str(e) for e in req.get("emails") or []]
    if op == "state":
        want = str(req.get("site") or "")
        rows = []
        for d, s in ([site_of(want)] if want else sorted(discover_sites().items())):
            try:
                rows.append(_uye_state(d, s, emails))
            except Exception as exc:
                rows.append({"domain": d, "error": str(exc)[:200], "users": [], "plugins": [], "guard": ""})
        return {"ok": True, "sites": rows}
    domain, s = site_of(req.get("site"))
    if op not in ("set", "undo", "link") or not emails:
        raise ValueError("Bilinmeyen işlem")
    p = {"op": op, "emails": emails, "owners": [str(e) for e in req.get("owners") or []]}
    if op == "set":
        p.update(on=bool(req.get("on")), name=str(req.get("name") or emails[0])[:80], until=int(req.get("until") or 0),
                 plugins=[x for x in req.get("plugins") or [] if SLUG_RE.match(str(x))], features=[x for x in req.get("features") or [] if x in ("yazi", "sayfa", "medya")])
        if p["on"]:
            data = sys.stdin.buffer.read(1024 * 1024)
            if not data.startswith(b"<?php") or b"AGFO Uyelik" not in data[:300]:
                raise ValueError("Üyelik dosyası geçersiz")
            if _uye_guard(s) != hashlib.sha256(data).hexdigest():
                _uye_install(domain, s, data)
    res = _uye(s, **p)
    if op != "link":
        purge_cache(domain, s["user"])
    return dict(res, ok=True, site=domain)


def _uye_install(domain, s, data):
    """The file goes in first and the site is checked; no right changes when the site does not take it."""
    path = _uye_path(s)
    php = next((c for c in PHP_CANDIDATES if os.path.isfile(c)), None)
    if not php or subprocess.run([php, "-l"], input=data, capture_output=True, timeout=30).returncode != 0:
        raise ValueError("Üyelik dosyasında PHP hatası")
    old = None
    if os.path.isfile(path):
        with open(path, "rb") as fh:
            old = fh.read(1024 * 1024)
    before = _snip_probe(domain)
    put = lambda b: _as_user(s, 'mkdir -p "$(dirname "$1")" && cat > "$1.new" && chmod 644 "$1.new" && mv -f "$1.new" "$1"', [path], b)
    put(data)
    time.sleep(3)
    why = _snip_broken(before, _snip_probe(domain))
    if why:
        put(old) if old is not None else _as_user(s, 'rm -f "$1"', [path])
        raise RuntimeError(why + ". Hiçbir şey değiştirilmedi.")


# ------------------------------------------------------------------ 2.21.0: computers that may open the WordPress sign-in
PASS_DIR = "/var/lib/agfo-erisim/ip"
PASS_CRON = "/etc/cron.d/agfo-erisim"


def pass_write(ips):
    """One empty file for each address. The web server and the sites only look whether it is there."""
    os.makedirs(PASS_DIR, mode=0o755, exist_ok=True)
    for d in (os.path.dirname(PASS_DIR), PASS_DIR):
        os.chmod(d, 0o755)
    ips = {str(ipaddress.IPv4Address(x)) for x in ips}
    for f in os.listdir(PASS_DIR):
        if f not in ips:
            os.unlink(os.path.join(PASS_DIR, f))
    for ip in ips:
        p = os.path.join(PASS_DIR, ip)
        with open(p, "w"):
            pass
        os.chmod(p, 0o644)
        os.utime(p)
    if not os.path.exists(PASS_CRON):
        # When the list is no longer refreshed it empties itself: the sign-in closes, it never stays open.
        with open(PASS_CRON, "w") as fh:
            fh.write("*/5 * * * * root find %s -type f -mmin +20 -delete\n" % PASS_DIR)
        os.chmod(PASS_CRON, 0o644)


def act_pass(req):
    pass_write(req.get("ips") or [])
    return {"ok": True}


ACTIONS = {"pass": act_pass, "uye": act_uye, "pro": act_pro, "mesh_auto": act_mesh_auto, "snip": act_snip, "scan": act_scan, "pack": act_pack, "deploy": act_deploy, "rollback": act_rollback, "backups": act_backups, "removed": act_removed, "remove": act_remove,
           "tools": act_tools, "health": act_health, "wpb_sites": act_wpb_sites, "wpb_list": act_wpb_list,
           "wpb_job": act_wpb_job, "wpb_create": act_wpb_create, "wpb_restore": act_wpb_restore, "wp_free": act_wp_free,
           "tpl_export": act_tpl_export, "tpl_import": act_tpl_import,
           "rec_sites": act_rec_sites, "rec_status": act_rec_status, "rec_action": act_rec_action,
           "guard_state": act_guard_state, "guard_set": act_guard_set,
           "mesh_state": act_mesh_state, "mesh_join": act_mesh_join, "mesh_trust": act_mesh_trust}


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
