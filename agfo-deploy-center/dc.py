#!/usr/bin/env python3
"""AGFO Deploy Center (Netcup): plugin archive (git + ZIP) and controlled rollout to every
WordPress site on Netcup (local) and Hetzner (SSH). Python 3.8+ stdlib only.

CLI: agfo-deploy <command>   (see `agfo-deploy -h`)
"""
import argparse
import base64
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile

APP_VERSION = "1.0.0"
APP = os.environ.get("AGFO_DC_APP", "/opt/agfo-deploy-center")
STATE = os.environ.get("AGFO_DC_STATE", "/var/lib/agfo/deploy-center")
CONFIG = os.path.join(STATE, "config.json")
REPO = os.path.join(STATE, "archive", "repo")
ZIPS = os.path.join(STATE, "archive", "zips")
INDEX = os.path.join(STATE, "archive", "index.json")
INVENTORY = os.path.join(STATE, "inventory.json")
JOBS = os.path.join(STATE, "jobs")
AUDIT = os.path.join(STATE, "audit.log")
AGENT_REMOTE = "/opt/agfo-deploy-center-agent/agent.py"
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,80}$")
PHP_LINT = ["/usr/local/lsws/lsphp83/bin/php", "/usr/local/lsws/lsphp84/bin/php", "/usr/bin/php"]
LOCK = threading.RLock()


# ------------------------------------------------------------------ helpers
def now():
    return time.strftime("%Y-%m-%d %H:%M:%S")


def jload(path, default):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return default


def jsave(path, data, mode=0o600):
    os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False, sort_keys=True)
    os.replace(tmp, path)


def audit(event, **kw):
    row = dict(ts=now(), event=event, **kw)
    try:
        fd = os.open(AUDIT, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def vkey(v):
    parts = re.findall(r"\d+|[a-zA-Z]+", str(v or ""))
    return [(0, int(p)) if p.isdigit() else (-1, p) for p in parts] or [(0, 0)]


def vcmp(a, b):
    ka, kb = vkey(a), vkey(b)
    return (ka > kb) - (ka < kb)


def config():
    cfg = jload(CONFIG, {})
    cfg.setdefault("canary", "agfo.dev")
    cfg.setdefault("servers", {"netcup": {"kind": "local"}, "hetzner": {"kind": "ssh", "cmd_file": "/root/hz.sh"}})
    return cfg


# ------------------------------------------------------------------ servers
class AgentError(Exception):
    pass


def server_cmd(server):
    s = config()["servers"].get(server)
    if not s:
        raise AgentError("unknown server %s" % server)
    if s["kind"] == "local":
        return []
    cmd = open(s["cmd_file"], encoding="utf-8").read().strip()
    return shlex.split(cmd)


def agent(server, req, data=None, timeout=900):
    b64 = base64.b64encode(json.dumps(req).encode()).decode()
    pre = server_cmd(server)
    if pre:
        argv = pre + ["python3 %s %s" % (AGENT_REMOTE, b64)]
    else:
        argv = ["python3", os.path.join(APP, "agent.py"), b64]
    r = subprocess.run(argv, input=data or b"", capture_output=True, timeout=timeout)
    line = (r.stdout.decode("utf-8", "replace").strip().splitlines() or [""])[-1]
    try:
        res = json.loads(line)
    except ValueError:
        raise AgentError("%s ajan yanıtı okunamadı: %s" % (server, (r.stderr.decode("utf-8", "replace") or line)[-300:]))
    return res


def push_agent(server):
    pre = server_cmd(server)
    if not pre:
        return True
    src = open(os.path.join(APP, "agent.py"), "rb").read()
    script = "install -d -m 0700 /opt/agfo-deploy-center-agent && cat > %s.tmp && chmod 0700 %s.tmp && mv %s.tmp %s" % (
        AGENT_REMOTE, AGENT_REMOTE, AGENT_REMOTE, AGENT_REMOTE)
    r = subprocess.run(pre + [script], input=src, capture_output=True, timeout=60)
    return r.returncode == 0


# ------------------------------------------------------------------ archive
def git(*args, check=True):
    env = dict(os.environ, GIT_AUTHOR_NAME="AGFO Deploy Center", GIT_AUTHOR_EMAIL="deploy-center@agfocert.net",
               GIT_COMMITTER_NAME="AGFO Deploy Center", GIT_COMMITTER_EMAIL="deploy-center@agfocert.net")
    r = subprocess.run(["git", "-C", REPO] + list(args), capture_output=True, env=env, timeout=300)
    if check and r.returncode != 0:
        raise RuntimeError("git %s: %s" % (args[0], r.stderr.decode("utf-8", "replace")[-300:]))
    return r.stdout.decode("utf-8", "replace").strip()


def ensure_repo():
    os.makedirs(REPO, mode=0o700, exist_ok=True)
    os.makedirs(ZIPS, mode=0o700, exist_ok=True)
    if not os.path.isdir(os.path.join(REPO, ".git")):
        git("init", "-q")
        git("config", "core.fileMode", "false")
        with open(os.path.join(REPO, "README.md"), "w") as fh:
            fh.write("# AGFO Deploy Center arşivi\n\nHer eklenti `plugins/<slug>/` altında; her sürüm bir commit ve `<slug>/<sürüm>-<iz>` etiketi.\n")
        git("add", "README.md")
        git("commit", "-q", "-m", "Arşiv başlangıcı")


def index():
    return jload(INDEX, {"plugins": {}})


def tree_hash_dir(path):
    sys.path.insert(0, APP)
    import agent as _a  # same hash as the agent
    return _a.tree_hash(path)


def archive_dir(slug, srcdir, version, name, source, status):
    """srcdir contains the plugin files (the <slug> folder itself). Returns version entry."""
    digest, files = tree_hash_dir(srcdir)
    with LOCK:
        idx = index()
        p = idx["plugins"].setdefault(slug, {"name": name, "versions": {}})
        p["name"] = name or p.get("name") or slug
        for key, e in p["versions"].items():
            if e["hash"] == digest:
                return key, e, False
        key = version or "0"
        if key in p["versions"]:  # same version number, different content
            key = "%s+%s" % (version, digest[:8])
            status = "conflict"
            p["versions"][version]["status"] = "conflict" if p["versions"][version]["status"] != "approved" else p["versions"][version]["status"]
        ensure_repo()
        dest = os.path.join(REPO, "plugins", slug)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        shutil.copytree(srcdir, dest, symlinks=False)
        git("add", "-A", "plugins/%s" % slug)
        msg = "%s %s (%s)" % (slug, version or "?", source)
        if git("status", "--porcelain", "plugins/%s" % slug):
            git("commit", "-q", "-m", msg)
        commit = git("rev-parse", "HEAD")
        tag = "%s/%s-%s" % (slug, re.sub(r"[^0-9A-Za-z._-]", "_", version or "x"), digest[:8])
        git("tag", "-f", tag, check=False)
        zdir = os.path.join(ZIPS, slug)
        os.makedirs(zdir, mode=0o700, exist_ok=True)
        zpath = os.path.join(zdir, "%s-%s.zip" % (slug, re.sub(r"[^0-9A-Za-z.+_-]", "_", key)))
        with zipfile.ZipFile(zpath, "w", zipfile.ZIP_DEFLATED) as zf:
            for dp, dirs, names in os.walk(srcdir):
                dirs.sort()
                for n in sorted(names):
                    fp = os.path.join(dp, n)
                    if os.path.islink(fp):
                        continue
                    zf.write(fp, os.path.join(slug, os.path.relpath(fp, srcdir)))
        zbytes = open(zpath, "rb").read()
        entry = {"version": version, "hash": digest, "files": files, "zip": os.path.relpath(zpath, ZIPS),
                 "sha256": hashlib.sha256(zbytes).hexdigest(), "size": len(zbytes), "source": source,
                 "status": status, "commit": commit, "tag": tag, "archived_at": now()}
        p["versions"][key] = entry
        jsave(INDEX, idx)
    audit("archive", slug=slug, version=key, source=source, status=status)
    return key, entry, True


def latest_approved(slug):
    p = index()["plugins"].get(slug)
    if not p:
        return None, None
    best = None
    for key, e in p["versions"].items():
        if e["status"] != "approved":
            continue
        if best is None or vcmp(e["version"], p["versions"][best]["version"]) > 0:
            best = key
    return (best, p["versions"][best]) if best else (None, None)


def zip_to_targz(zpath, slug):
    buf = io.BytesIO()
    import tarfile
    with zipfile.ZipFile(zpath) as zf, tarfile.open(fileobj=buf, mode="w:gz") as tf:
        for info in zf.infolist():
            if info.is_dir():
                continue
            data = zf.read(info)
            ti = tarfile.TarInfo(info.filename)
            ti.size = len(data)
            ti.mode = 0o644
            ti.mtime = int(time.time())
            tf.addfile(ti, io.BytesIO(data))
    return buf.getvalue()


# --------------------------------------------------------------------- scan
def scan(import_new=True, log=print):
    inv = {"scanned_at": now(), "sites": {}, "errors": {}}
    for server in config()["servers"]:
        if not push_agent(server):
            inv["errors"][server] = "ajan kopyalanamadı"
            continue
        try:
            r = agent(server, {"action": "scan"}, timeout=1800)
        except Exception as exc:
            inv["errors"][server] = str(exc)[:300]
            continue
        if not r.get("ok"):
            inv["errors"][server] = r.get("error", "?")
            continue
        for d, s in r["sites"].items():
            s["server"] = server
            inv["sites"][d] = s
        log("%s: %d site" % (server, len(r["sites"])))
    with LOCK:
        jsave(INVENTORY, inv)
    if import_new:
        initial = not index()["plugins"]
        import_from_inventory(inv, initial=initial, log=log)
    audit("scan", sites=len(inv["sites"]), errors=inv["errors"])
    return inv


def import_from_inventory(inv, initial=False, log=print):
    known = {}
    for slug, p in index()["plugins"].items():
        for key, e in p["versions"].items():
            known[(slug, e["hash"])] = key
    todo = {}
    for d, s in sorted(inv["sites"].items()):
        for slug, pl in s["plugins"].items():
            if (slug, pl["hash"]) in known or (slug, pl["hash"]) in todo:
                continue
            todo[(slug, pl["hash"])] = (d, s["server"], pl)
    for (slug, h), (d, server, pl) in sorted(todo.items()):
        try:
            r = agent(server, {"action": "pack", "site": d, "slug": slug}, timeout=900)
            if not r.get("ok"):
                log("ALINAMADI %s @ %s: %s" % (slug, d, r.get("error")))
                continue
            tmp = tempfile.mkdtemp(prefix="dc-imp-")
            try:
                import tarfile
                with tarfile.open(fileobj=io.BytesIO(base64.b64decode(r["tar_b64"])), mode="r:gz") as tf:
                    for m in tf.getmembers():
                        if m.name.startswith("/") or ".." in m.name.split("/") or not (m.isfile() or m.isdir()):
                            raise ValueError("unsafe member")
                    tf.extractall(tmp)
                status = "approved" if initial else "unreviewed"
                key, e, new = archive_dir(slug, os.path.join(tmp, slug), pl["version"], pl["name"], d, status)
                if new:
                    log("arşivlendi %s %s (%s, %s)" % (slug, key, d, e["status"]))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        except Exception as exc:
            log("HATA %s @ %s: %s" % (slug, d, str(exc)[:200]))


# ------------------------------------------------------------------- upload
def lint_dir(path):
    php = next((p for p in PHP_LINT if os.path.isfile(p)), None)
    if not php:
        return []
    errors = []
    for dp, dirs, names in os.walk(path):
        dirs[:] = [d for d in dirs if d not in ("vendor", "node_modules")]
        for n in names:
            if n.endswith(".php"):
                r = subprocess.run([php, "-l", os.path.join(dp, n)], capture_output=True, timeout=60)
                if r.returncode != 0:
                    errors.append((os.path.relpath(os.path.join(dp, n), path), r.stdout.decode("utf-8", "replace")[-200:]))
    return errors


def upload(zbytes, filename="upload.zip", source="yükleme"):
    if len(zbytes) > 150 * 1024 * 1024:
        raise ValueError("ZIP 150 MB'den büyük")
    tmp = tempfile.mkdtemp(prefix="dc-up-")
    try:
        with zipfile.ZipFile(io.BytesIO(zbytes)) as zf:
            names = [n for n in zf.namelist() if not n.startswith("__MACOSX/")]
            tops = {n.split("/")[0] for n in names if n.strip("/")}
            if len(tops) != 1:
                raise ValueError("ZIP tek bir eklenti klasörü içermeli (bulunan: %s)" % ", ".join(sorted(tops))[:200])
            slug = tops.pop()
            if not SLUG_RE.match(slug):
                raise ValueError("geçersiz klasör adı: %s" % slug)
            for n in names:
                if n.startswith("/") or ".." in n.split("/"):
                    raise ValueError("güvensiz yol: %s" % n)
                zf.extract(n, tmp)
        src = os.path.join(tmp, slug)
        sys.path.insert(0, APP)
        import agent as _a
        main, h = _a.plugin_main(src)
        if not main or not h.get("version"):
            raise ValueError("eklenti başlığı (Plugin Name / Version) bulunamadı")
        errs = lint_dir(src)
        if errs:
            raise ValueError("PHP sözdizimi hatası: %s — %s" % errs[0])
        key, e, new = archive_dir(slug, src, h["version"], h.get("name", slug), source, "approved")
        if not new and e["status"] != "approved":
            with LOCK:
                idx = index()
                idx["plugins"][slug]["versions"][key]["status"] = "approved"
                jsave(INDEX, idx)
            e["status"] = "approved"
        return {"slug": slug, "version": key, "name": h.get("name", slug), "new": new, "entry": e}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------- deploy
def plan(slug, version_key=None, sites=None):
    idx = index()
    if slug not in idx["plugins"]:
        raise ValueError("arşivde yok: %s" % slug)
    if version_key:
        e = idx["plugins"][slug]["versions"].get(version_key)
        if not e:
            raise ValueError("sürüm yok: %s" % version_key)
        if e["status"] == "conflict":
            raise ValueError("çakışmalı sürüm; önce onaylayın")
    else:
        version_key, e = latest_approved(slug)
        if not e:
            raise ValueError("onaylı sürüm yok")
    inv = jload(INVENTORY, {"sites": {}})
    targets, skipped = [], []
    for d, s in sorted(inv["sites"].items()):
        pl = s["plugins"].get(slug)
        if sites and d not in sites:
            continue
        if not pl:
            continue  # only where installed (scope rules come in stage 2)
        if pl["hash"] == e["hash"]:
            skipped.append({"site": d, "reason": "aynı sürüm"})
            continue
        c = vcmp(pl["version"], e["version"])
        if c > 0:
            skipped.append({"site": d, "reason": "sitede daha yeni (%s)" % pl["version"]})
            continue
        if c == 0 and not (sites and d in sites):
            skipped.append({"site": d, "reason": "aynı sürüm numarası, farklı içerik"})
            continue
        targets.append({"site": d, "server": s["server"], "from": pl["version"]})
    canary = config()["canary"]
    targets.sort(key=lambda t: (t["site"] != canary, t["site"]))
    return {"slug": slug, "version": version_key, "entry": e, "targets": targets, "skipped": skipped}


def new_job(kind, **meta):
    os.makedirs(JOBS, mode=0o700, exist_ok=True)
    jid = time.strftime("%Y%m%d-%H%M%S-") + hashlib.sha1(os.urandom(8)).hexdigest()[:6]
    job = dict(id=jid, kind=kind, state="running", started=now(), log=[], results=[], **meta)
    jsave(os.path.join(JOBS, jid + ".json"), job)
    return job


def job_log(job, msg):
    job["log"].append("%s %s" % (time.strftime("%H:%M:%S"), msg))
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)


def deploy(slug, version_key=None, sites=None, actor="cli", log=print, job=None):
    p = plan(slug, version_key, sites)
    e = p["entry"]
    job = job or new_job("deploy", slug=slug, version=p["version"], actor=actor)
    say = (lambda m: (job_log(job, m), log(m)))
    if not p["targets"]:
        say("hedef yok (%d site atlandı)" % len(p["skipped"]))
        job["state"] = "done"
        jsave(os.path.join(JOBS, job["id"] + ".json"), job)
        return job
    data = zip_to_targz(os.path.join(ZIPS, e["zip"]), slug)
    pushed = set()
    for t in p["targets"]:
        if t["server"] not in pushed:
            push_agent(t["server"])
            pushed.add(t["server"])
        say("%s: %s -> %s başlıyor" % (t["site"], t["from"], e["version"]))
        try:
            r = agent(t["server"], {"action": "deploy", "site": t["site"], "slug": slug, "version": e["version"],
                                    "expect_hash": e["hash"]}, data=data)
        except Exception as exc:
            r = {"ok": False, "error": str(exc)[:300]}
        for line in r.get("log", []):
            say("  " + line)
        job["results"].append({"site": t["site"], "ok": bool(r.get("ok")), "rolled_back": r.get("rolled_back", False),
                               "error": r.get("error", ""), "health": r.get("health")})
        if r.get("ok"):
            with LOCK:
                inv = jload(INVENTORY, {"sites": {}})
                site = inv["sites"].get(t["site"])
                if site is not None:
                    site["plugins"][slug] = dict(site["plugins"].get(slug, {}), version=e["version"], hash=e["hash"])
                    jsave(INVENTORY, inv)
            say("%s: TAMAM" % t["site"])
        else:
            say("%s: BAŞARISIZ — %s. Dağıtım durduruldu." % (t["site"], r.get("error") or "; ".join((r.get("health") or {}).get("problems", []))))
            job["state"] = "failed"
            jsave(os.path.join(JOBS, job["id"] + ".json"), job)
            audit("deploy_failed", slug=slug, version=p["version"], site=t["site"], actor=actor)
            return job
    job["state"] = "done"
    job["finished"] = now()
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    audit("deploy", slug=slug, version=p["version"], sites=[t["site"] for t in p["targets"]], actor=actor)
    return job


def rollback(slug, site, backup=None, actor="cli"):
    inv = jload(INVENTORY, {"sites": {}})
    s = inv["sites"].get(site)
    if not s:
        raise ValueError("site bilinmiyor")
    r = agent(s["server"], {"action": "rollback", "site": site, "slug": slug, "backup": backup})
    audit("rollback", slug=slug, site=site, ok=r.get("ok"), actor=actor)
    return r


def set_status(slug, key, status):
    if status not in ("approved", "unreviewed", "rejected"):
        raise ValueError("durum geçersiz")
    with LOCK:
        idx = index()
        idx["plugins"][slug]["versions"][key]["status"] = status
        jsave(INDEX, idx)
    audit("status", slug=slug, version=key, status=status)


def overview():
    idx = index()
    inv = jload(INVENTORY, {"sites": {}, "scanned_at": None, "errors": {}})
    rows = []
    for slug, p in sorted(idx["plugins"].items()):
        lk, le = latest_approved(slug)
        sites = []
        for d, s in sorted(inv["sites"].items()):
            pl = s["plugins"].get(slug)
            if not pl:
                continue
            if le and pl["hash"] == le["hash"]:
                st = "current"
            elif le and vcmp(pl["version"], le["version"]) > 0:
                st = "newer"
            elif le and vcmp(pl["version"], le["version"]) == 0:
                st = "differs"
            elif le:
                st = "older"
            else:
                st = "unknown"
            sites.append({"site": d, "version": pl["version"], "state": st})
        pending = [k for k, e in p["versions"].items() if e["status"] in ("unreviewed", "conflict")]
        rows.append({"slug": slug, "name": p.get("name", slug), "latest": lk, "latest_version": le["version"] if le else None,
                     "versions": sorted(p["versions"], key=lambda k: vkey(p["versions"][k]["version"]), reverse=True),
                     "pending": pending, "sites": sites})
    return {"scanned_at": inv.get("scanned_at"), "errors": inv.get("errors", {}), "plugins": rows,
            "sites": sorted(inv["sites"]), "canary": config()["canary"]}


# ---------------------------------------------------------------------- CLI
def cli(argv=None):
    ap = argparse.ArgumentParser(prog="agfo-deploy", description="AGFO Deploy Center")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("scan", help="iki sunucuyu tara, yeni sürümleri arşive al")
    sub.add_parser("list", help="eklentiler ve sitelerdeki sürümler")
    a = sub.add_parser("show")
    a.add_argument("slug")
    a = sub.add_parser("upload", help="ZIP'i doğrula ve arşive al (onaylı)")
    a.add_argument("zip")
    a = sub.add_parser("plan")
    a.add_argument("slug")
    a.add_argument("--version")
    a.add_argument("--sites")
    a = sub.add_parser("deploy")
    a.add_argument("slug")
    a.add_argument("--version")
    a.add_argument("--sites")
    a.add_argument("--yes", action="store_true")
    a = sub.add_parser("rollback")
    a.add_argument("slug")
    a.add_argument("site")
    a.add_argument("--backup")
    a = sub.add_parser("approve")
    a.add_argument("slug")
    a.add_argument("version")
    a = sub.add_parser("reject")
    a.add_argument("slug")
    a.add_argument("version")
    sub.add_parser("jobs")
    sub.add_parser("serve")
    sub.add_parser("version")
    args = ap.parse_args(argv)
    if args.cmd == "version":
        print(APP_VERSION)
    elif args.cmd == "scan":
        inv = scan()
        print("tarama: %d site, hata: %s" % (len(inv["sites"]), inv["errors"] or "yok"))
    elif args.cmd == "list":
        o = overview()
        print("son tarama:", o["scanned_at"])
        for r in o["plugins"]:
            marks = " ".join("%s=%s%s" % (s["site"], s["version"], {"current": "", "older": "↓", "newer": "↑", "differs": "≠", "unknown": "?"}[s["state"]]) for s in r["sites"])
            print("%-40s %-10s %s%s" % (r["slug"], r["latest_version"] or "-", marks, ("  [bekleyen: %s]" % ",".join(r["pending"])) if r["pending"] else ""))
    elif args.cmd == "show":
        print(json.dumps(index()["plugins"].get(args.slug), indent=2, ensure_ascii=False))
    elif args.cmd == "upload":
        print(json.dumps(upload(open(args.zip, "rb").read(), os.path.basename(args.zip), "cli"), indent=2, ensure_ascii=False))
    elif args.cmd == "plan":
        p = plan(args.slug, args.version, args.sites.split(",") if args.sites else None)
        print("%s %s" % (p["slug"], p["version"]))
        for t in p["targets"]:
            print("  -> %s (%s, şu an %s)" % (t["site"], t["server"], t["from"]))
        for s in p["skipped"]:
            print("  atla %s: %s" % (s["site"], s["reason"]))
    elif args.cmd == "deploy":
        p = plan(args.slug, args.version, args.sites.split(",") if args.sites else None)
        if not args.yes:
            print("hedefler: %s\nonay için --yes ekleyin" % ", ".join(t["site"] for t in p["targets"]))
            return 2
        job = deploy(args.slug, args.version, args.sites.split(",") if args.sites else None, actor="cli")
        return 0 if job["state"] == "done" else 1
    elif args.cmd == "rollback":
        print(json.dumps(rollback(args.slug, args.site, args.backup), indent=2, ensure_ascii=False))
    elif args.cmd in ("approve", "reject"):
        set_status(args.slug, args.version, "approved" if args.cmd == "approve" else "rejected")
        print("ok")
    elif args.cmd == "jobs":
        for f in sorted(os.listdir(JOBS) if os.path.isdir(JOBS) else [], reverse=True)[:20]:
            j = jload(os.path.join(JOBS, f), {})
            print(j.get("id"), j.get("kind"), j.get("slug"), j.get("version"), j.get("state"))
    elif args.cmd == "serve":
        sys.path.insert(0, APP)
        import panel
        panel.serve()
    else:
        ap.print_help()
        return 1
    return 0


if __name__ == "__main__":
    if os.geteuid() != 0:
        sys.exit("Root gerekli.")
    sys.exit(cli())
