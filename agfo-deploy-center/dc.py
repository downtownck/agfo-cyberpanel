#!/usr/bin/env python3
"""AGFO Deploy Center (Netcup): plugin archive (git + ZIP) and controlled rollout to every
WordPress site on Netcup (local) and Hetzner (SSH). Python 3.8+ stdlib only.

CLI: agfo-deploy <command>   (see `agfo-deploy -h`)
"""
import argparse
import base64
import hashlib
import io
import ipaddress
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
import urllib.request
import zipfile

APP_VERSION = "2.21.0"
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
SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,80}$")  # 2.7.0: upper case folder names too
KINDS = {"plugin": "plugins", "theme": "themes"}  # 1.1.0: index bucket / folder per kind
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
    cmd = shlex.split(open(s["cmd_file"], encoding="utf-8").read().strip())
    if os.path.basename(cmd[0]) == "ssh" and not any("control" in x.lower() for x in cmd):
        # 2.16.0: one connection stays open for 5 minutes; a new one takes 0.4 s for every request.
        cmd[1:1] = ["-o", "ControlMaster=auto", "-o", "ControlPath=/run/agfo-dc-%C", "-o", "ControlPersist=300",
                    "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3"]
    return cmd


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
        _PUSHED.pop(server, None)
        raise AgentError("%s ajan yanıtı okunamadı: %s" % (server, (r.stderr.decode("utf-8", "replace") or line)[-300:]))
    return res


_PUSHED = {}  # server -> (agent hash, time): the same file is not sent again for 10 minutes


def push_agent(server):
    pre = server_cmd(server)
    if not pre:
        return True
    src = open(os.path.join(APP, "agent.py"), "rb").read()
    digest = hashlib.sha256(src).hexdigest()
    old = _PUSHED.get(server)
    if old and old[0] == digest and time.time() - old[1] < 600:
        return True
    script = "install -d -m 0700 /opt/agfo-deploy-center-agent && cat > %s.tmp && chmod 0700 %s.tmp && mv %s.tmp %s" % (
        AGENT_REMOTE, AGENT_REMOTE, AGENT_REMOTE, AGENT_REMOTE)
    r = subprocess.run(pre + [script], input=src, capture_output=True, timeout=60)
    if r.returncode == 0:
        _PUSHED[server] = (digest, time.time())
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
    idx = jload(INDEX, {"plugins": {}})
    idx.setdefault("plugins", {})
    idx.setdefault("themes", {})
    return idx


def bucket(kind):
    if kind not in KINDS:
        raise ValueError("tür geçersiz: %s" % kind)
    return KINDS[kind]


def item_main(kind, path):
    sys.path.insert(0, APP)
    import agent as _a
    return _a.item_main(kind, path)


def tree_hash_dir(path):
    sys.path.insert(0, APP)
    import agent as _a  # same hash as the agent
    return _a.tree_hash(path)


def archive_dir(slug, srcdir, version, name, source, status, kind="plugin"):
    """srcdir contains the plugin files (the <slug> folder itself). Returns version entry."""
    digest, files = tree_hash_dir(srcdir)
    with LOCK:
        idx = index()
        p = idx[bucket(kind)].setdefault(slug, {"name": name, "versions": {}})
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
        dest = os.path.join(REPO, bucket(kind), slug)
        if os.path.isdir(dest):
            shutil.rmtree(dest)
        shutil.copytree(srcdir, dest, symlinks=False)
        rel = "%s/%s" % (bucket(kind), slug)
        git("add", "-A", rel)
        msg = "%s%s %s (%s)" % ("tema " if kind == "theme" else "", slug, version or "?", source)
        if git("status", "--porcelain", rel):
            git("commit", "-q", "-m", msg)
        commit = git("rev-parse", "HEAD")
        tag = "%s%s/%s-%s" % ("theme/" if kind == "theme" else "", slug, re.sub(r"[^0-9A-Za-z._-]", "_", version or "x"), digest[:8])
        git("tag", "-f", tag, check=False)
        zdir = os.path.join(ZIPS, slug) if kind == "plugin" else os.path.join(ZIPS, "themes", slug)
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
    audit("archive", kind=kind, slug=slug, version=key, source=source, status=status)
    return key, entry, True


def latest_approved(slug, kind="plugin", idx=None):
    p = (idx or index())[bucket(kind)].get(slug)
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
def scan(import_new=True, log=print, job=None):
    def step(n, what):  # 2.14.0: progress for the panel's bar
        if job is not None:
            job.update(total=len(config()["servers"]) + 2, step=n, now=what)
            jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    inv = {"scanned_at": now(), "sites": {}, "errors": {}}
    for n, server in enumerate(config()["servers"]):
        step(n, SERVER_LABELS.get(server, server))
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
    step(len(config()["servers"]), "Mesh")
    try:
        mesh_auto("get")
    except Exception as exc:
        log("Mesh otomatik güncelleme okunamadı: %s" % exc)
    step(len(config()["servers"]) + 1, "Yeni sürümler")
    try:
        r = upstream_check()
        log("kaynak: %d öğede yeni sürüm" % len(upstream_rows()))
        for x in r["errors"]:
            log("kaynak okunamadı: %s" % x)
    except Exception as exc:
        log("kaynak okunamadı: %s" % exc)
    return inv


def import_from_inventory(inv, initial=False, log=print):
    idx = index()
    known = {}
    for kind in KINDS:
        for slug, p in idx[bucket(kind)].items():
            for key, e in p["versions"].items():
                known[(kind, slug, e["hash"])] = key
    todo = {}
    for d, s in sorted(inv["sites"].items()):
        for kind in KINDS:
            for slug, pl in s.get(bucket(kind), {}).items():
                k = (kind, slug, pl["hash"])
                if k in known or k in todo:
                    continue
                todo[k] = (d, s["server"], pl)
    for (kind, slug, h), (d, server, pl) in sorted(todo.items()):
        try:
            r = agent(server, {"action": "pack", "site": d, "slug": slug, "kind": kind}, timeout=900)
            if not r.get("ok"):
                log("ALINAMADI %s %s @ %s: %s" % (kind, slug, d, r.get("error")))
                continue
            tmp = tempfile.mkdtemp(prefix="dc-imp-")
            try:
                import tarfile
                with tarfile.open(fileobj=io.BytesIO(base64.b64decode(r["tar_b64"])), mode="r:gz") as tf:
                    for m in tf.getmembers():
                        if m.name.startswith("/") or ".." in m.name.split("/") or not (m.isfile() or m.isdir()):
                            raise ValueError("unsafe member")
                    tf.extractall(tmp)
                status = "approved" if (initial or not idx[bucket(kind)]) else "unreviewed"
                key, e, new = archive_dir(slug, os.path.join(tmp, slug), pl["version"], pl["name"], d, status, kind)
                if new:
                    log("arşivlendi %s %s %s (%s, %s)" % (kind, slug, key, d, e["status"]))
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        except Exception as exc:
            log("HATA %s %s @ %s: %s" % (kind, slug, d, str(exc)[:200]))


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
        kind = "plugin"
        main, h = item_main("plugin", src)
        if not main:
            kind = "theme"
            main, h = item_main("theme", src)
        if not main or not h.get("version"):
            raise ValueError("eklenti (Plugin Name / Version) ya da tema (style.css: Theme Name / Version) başlığı bulunamadı")
        errs = lint_dir(src)
        if errs:
            raise ValueError("PHP sözdizimi hatası: %s — %s" % errs[0])
        key, e, new = archive_dir(slug, src, h["version"], h.get("name", slug), source, "approved", kind)
        if not new and e["status"] != "approved":
            with LOCK:
                idx = index()
                idx[bucket(kind)][slug]["versions"][key]["status"] = "approved"
                jsave(INDEX, idx)
            e["status"] = "approved"
        return {"kind": kind, "slug": slug, "version": key, "name": h.get("name", slug), "new": new, "entry": e}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------- deploy
def plan(slug, version_key=None, sites=None, kind="plugin"):
    idx = index()
    b = bucket(kind)
    if slug not in idx[b]:
        raise ValueError("arşivde yok: %s" % slug)
    if version_key:
        e = idx[b][slug]["versions"].get(version_key)
        if not e:
            raise ValueError("sürüm yok: %s" % version_key)
        if e["status"] == "conflict":
            raise ValueError("çakışmalı sürüm; önce onaylayın")
    else:
        version_key, e = latest_approved(slug, kind)
        if not e:
            raise ValueError("onaylı sürüm yok")
    inv = jload(INVENTORY, {"sites": {}})
    targets, skipped = [], []
    names = pro_by_hash(inv, b, slug)
    for d, s in sorted(inv["sites"].items()):
        pl = s.get(b, {}).get(slug)
        if sites and d not in sites:
            continue
        if not pl:
            continue  # only where installed (scope rules come in stage 2)
        if pl["hash"] == e["hash"]:
            skipped.append({"site": d, "reason": "aynı sürüm"})
            continue
        if not is_own(slug, pl.get("author", "")) and is_pro(pl.get("name")) != names.get(e["hash"], is_pro(pl.get("name"))):
            skipped.append({"site": d, "reason": "ücretli / ücretsiz sürüm farklı"})
            continue
        c = vcmp(pl["version"], e["version"])
        if c > 0:
            skipped.append({"site": d, "reason": "sitede daha yeni (%s)" % pl["version"]})
            continue
        if c == 0 and not (sites and d in sites):
            skipped.append({"site": d, "reason": "aynı sürüm numarası, farklı içerik"})
            continue
        targets.append({"site": d, "server": s["server"], "from": pl["version"],
                        "active": kind == "theme" and s.get("active_theme") in (slug,) })
    canary = config()["canary"]
    targets.sort(key=lambda t: (t["site"] != canary, t["site"]))
    return {"kind": kind, "slug": slug, "version": version_key, "entry": e, "targets": targets, "skipped": skipped}


def new_job(kind, **meta):
    os.makedirs(JOBS, mode=0o700, exist_ok=True)
    jid = time.strftime("%Y%m%d-%H%M%S-") + hashlib.sha1(os.urandom(8)).hexdigest()[:6]
    job = dict(id=jid, kind=kind, state="running", started=now(), log=[], results=[], **meta)
    jsave(os.path.join(JOBS, jid + ".json"), job)
    return job


def job_log(job, msg):
    job["log"].append("%s %s" % (time.strftime("%H:%M:%S"), msg))
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)


def deploy(slug, version_key=None, sites=None, actor="cli", log=print, job=None, kind="plugin", backup=True, finish=True):
    p = plan(slug, version_key, sites, kind)
    e = p["entry"]
    job = job or new_job("deploy", slug=slug, version=p["version"], actor=actor, item_kind=kind)
    say = (lambda m: (job_log(job, m), log(m)))
    if not p["targets"]:
        say("hedef yok (%d site atlandı)" % len(p["skipped"]))
        if not finish:
            return job
        job["state"] = "done"
        jsave(os.path.join(JOBS, job["id"] + ".json"), job)
        return job
    data = zip_to_targz(os.path.join(ZIPS, e["zip"]), slug)
    if finish:
        job["total"] = len(p["targets"])
    pushed = set()
    for t in p["targets"]:
        if t["server"] not in pushed:
            push_agent(t["server"])
            pushed.add(t["server"])
        job["now"] = t["site"]
        say("%s: %s -> %s başlıyor" % (t["site"], t["from"], e["version"]))
        try:
            r = agent(t["server"], {"action": "deploy", "site": t["site"], "slug": slug, "version": e["version"],
                                    "expect_hash": e["hash"], "kind": kind, "backup": bool(backup)}, data=data)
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
                    site.setdefault(bucket(kind), {})[slug] = dict(site.get(bucket(kind), {}).get(slug, {}), version=e["version"], hash=e["hash"])
                    jsave(INVENTORY, inv)
            say("%s: TAMAM" % t["site"])
        else:
            job["errors"] = job.get("errors", 0) + 1
            audit("deploy_failed", kind=kind, slug=slug, version=p["version"], site=t["site"], actor=actor)
            reason = r.get("error") or "; ".join((r.get("health") or {}).get("problems", []))
            if t["site"] == config()["canary"]:
                say("%s: BAŞARISIZ — %s. Önce denenen sitede hata: bu öğenin diğer siteleri atlandı." % (t["site"], reason))
                break
            say("%s: BAŞARISIZ — %s. Atlandı, sonraki siteye geçiliyor." % (t["site"], reason))
            jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    if not finish:
        return job
    if version_key and not job.get("errors") and e["status"] == "unreviewed":
        set_status(slug, version_key, "approved", kind)  # 2.7.0: chosen by hand and healthy on every site
    job["state"] = "done" if not job.get("errors") else "partial"
    job["finished"] = now()
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    audit("deploy", kind=kind, slug=slug, version=p["version"], sites=[t["site"] for t in p["targets"]], actor=actor)
    return job


def rollback(slug, site, backup=None, actor="cli", kind="plugin", activate=False):
    inv = jload(INVENTORY, {"sites": {}})
    s = inv["sites"].get(site)
    if not s:
        raise ValueError("site bilinmiyor")
    push_agent(s["server"])
    r = agent(s["server"], {"action": "rollback", "site": site, "slug": slug, "backup": backup, "kind": kind, "activate": bool(activate)})
    audit("rollback", kind=kind, slug=slug, site=site, ok=r.get("ok"), actor=actor)
    if r.get("ok") and r.get("item"):
        with LOCK:
            inv = jload(INVENTORY, {"sites": {}})
            if site in inv["sites"]:
                b = inv["sites"][site].setdefault(bucket(kind), {})
                b[slug] = dict(b.get(slug, {}), **r["item"])
                jsave(INVENTORY, inv)
    return r


def backups(site, slug="", kind="plugin"):
    """Backups of one item on a site, or (no slug) items taken off the site that can be put back."""
    s = jload(INVENTORY, {"sites": {}})["sites"].get(site)
    if not s:
        raise ValueError("site bilinmiyor")
    push_agent(s["server"])
    r = agent(s["server"], {"action": "backups" if slug else "removed", "site": site, "slug": slug, "kind": kind}, timeout=60)
    if not r.get("ok"):
        raise RuntimeError(r.get("error") or "ajan hatası")
    return {"backups": r.get("backups") or [], "removed": r.get("removed") or []}


def remove(slug, sites, kind="plugin", actor="cli", log=print, job=None, backup=True, finish=True, inactive_only=False):
    """Remove an installed plugin/theme from the given sites, one by one; a failing site is skipped (1.3.0)."""
    inv = jload(INVENTORY, {"sites": {}})
    b = bucket(kind)
    targets = [d for d in sites if slug in inv["sites"].get(d, {}).get(b, {})]
    job = job or new_job("remove", slug=slug, actor=actor, item_kind=kind)
    say = (lambda m: (job_log(job, m), log(m)))
    if finish:
        job["total"] = len(targets)
    if not targets:
        say("kaldırılacak site yok")
    pushed = set()
    for d in targets:
        server = inv["sites"][d]["server"]
        if server not in pushed:
            push_agent(server)
            pushed.add(server)
        job["now"] = d
        say("%s: %s kaldırılıyor" % (d, slug))
        try:
            r = agent(server, {"action": "remove", "site": d, "slug": slug, "kind": kind, "backup": bool(backup), "inactive_only": bool(inactive_only)})
        except Exception as exc:
            r = {"ok": False, "error": str(exc)[:300]}
        for line in r.get("log", []):
            say("  " + line)
        job["results"].append({"site": d, "ok": bool(r.get("ok")), "error": r.get("error", "")})
        if not r.get("ok"):
            say("%s: BAŞARISIZ — %s. Atlandı, sonrakine geçiliyor." % (d, r.get("error") or "; ".join((r.get("health") or {}).get("problems", []))))
            job["errors"] = job.get("errors", 0) + 1
            jsave(os.path.join(JOBS, job["id"] + ".json"), job)
            audit("remove_failed", kind=kind, slug=slug, site=d, actor=actor)
            continue
        with LOCK:
            inv2 = jload(INVENTORY, {"sites": {}})
            inv2["sites"].get(d, {}).get(b, {}).pop(slug, None)
            if slug in inv2["sites"].get(d, {}).get("active_plugins", []):
                inv2["sites"][d]["active_plugins"].remove(slug)
            jsave(INVENTORY, inv2)
        say("%s: kaldırıldı%s" % (d, " (yedekten geri alınabilir)" if backup else ""))
    if not finish:
        return job
    job["state"] = "done" if not job.get("errors") else "partial"
    job["finished"] = now()
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    audit("remove", kind=kind, slug=slug, sites=targets, actor=actor)
    return job


def bulk(op, slugs, kind="plugin", sites=None, backup=True, actor="cli", log=print, job=None, inactive_only=False):
    """Run deploy (latest approved, installed sites) or remove (given sites) for several items in one job.
    A failing site or item is skipped and the job goes on (1.3.0); the job ends "partial" when anything failed."""
    if op not in ("deploy", "remove"):
        raise ValueError("işlem geçersiz")
    job = job or new_job("bulk-" + op, slug="%d öğe" % len(slugs), actor=actor, item_kind=kind)
    say = (lambda m: (job_log(job, m), log(m)))
    for i, slug in enumerate(slugs, 1):
        job.update(total=len(slugs), step=i - 1, now=slug)
        say("[%d/%d] %s" % (i, len(slugs), slug))
        try:
            if op == "deploy":
                deploy(slug, None, sites, actor=actor, log=lambda m: None, job=job, kind=kind, backup=backup, finish=False)
            else:
                remove(slug, sites or [], kind, actor=actor, log=lambda m: None, job=job, backup=backup, finish=False,
                       inactive_only=inactive_only)
        except Exception as exc:
            job["errors"] = job.get("errors", 0) + 1
            say("  atlandı: %s" % str(exc)[:300])
            continue
    job["state"] = "done" if not job.get("errors") else "partial"
    if job.get("errors"):
        say("Bitti: %d hata atlandı." % job["errors"])
    job["finished"] = now()
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    audit("bulk_" + op, kind=kind, slugs=slugs, sites=sites, backup=backup, actor=actor)
    return job


def update_many(items, job, actor="cli", log=print):
    """2.12.0: several items in one job, each with its own version and sites. Chosen by hand, so an unreviewed version that
    ends healthy on every site counts as approved."""
    say = (lambda m: (job_log(job, m), log(m)))
    job["total"] = sum(len(x["sites"]) for x in items)
    for i, it in enumerate(items, 1):
        slug, ver, kind = it["slug"], it["version"], it["kind"]
        say("[%d/%d] %s" % (i, len(items), slug))
        before = job.get("errors", 0)
        try:
            if ver.startswith(UP):
                upstream_deploy(it, job, say)
                continue
            deploy(slug, ver, it["sites"], actor=actor, log=lambda m: None, job=job, kind=kind, finish=False)
            if job.get("errors", 0) == before and index()[bucket(kind)][slug]["versions"][ver]["status"] == "unreviewed":
                set_status(slug, ver, "approved", kind)
        except Exception as exc:
            job["errors"] = job.get("errors", 0) + 1
            say("  atlandı: %s" % str(exc)[:300])
    job["state"] = "partial" if job.get("errors") else "done"
    job["finished"] = now()
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    audit("update_many", items=[[x["kind"], x["slug"], x["version"], x["sites"]] for x in items], actor=actor)
    return job


def check_updates(items):
    out = []
    for it in items if isinstance(items, list) else []:
        kind, slug, ver = it.get("kind"), str(it.get("slug", "")), str(it.get("version", ""))
        sites = [x for x in it.get("sites") or [] if isinstance(x, str)]
        if kind not in ("plugin", "theme") or not SLUG_RE.match(slug) or not ver or not sites:
            raise ValueError("güncelleme listesi geçersiz")
        if ver.startswith(UP):
            upstream_find(kind, slug, ver, sites)
        else:
            plan(slug, ver, sites, kind)  # raises when the version is unknown or rejected
        out.append({"kind": kind, "slug": slug, "version": ver, "sites": sites})
    if not out:
        raise ValueError("güncellenecek öğe yok")
    return out


# ---------------------------------------------------------------------- 2.13.0: new versions at the source
UPSTREAM = os.path.join(STATE, "upstream.json")
UP = "up:"
WPORG = "https://api.wordpress.org/%ss/info/1.2/?action=%s_information&request%%5Bslug%%5D=%s"
WPORG_FILES = "https://downloads.wordpress.org/"
PRO_PLUGINS = {"Code Snippets Pro (Premium)": "code-snippets-pro"}  # paid ones in use; the vendor is asked through a licensed site


def is_pro(name):
    return bool(re.search(r"\b(pro|premium)\b", str(name or ""), re.I))


def pro_by_hash(inv, b, slug):
    return {s[b][slug]["hash"]: is_pro(s[b][slug].get("name")) for s in inv["sites"].values() if slug in s.get(b, {}) and s[b][slug].get("name")}


def same_name(a, b):
    """A private plugin may carry the folder name of an unrelated one on WordPress.org: the names must agree too."""
    import html
    k = [re.sub(r"[^a-z0-9]", "", re.split(r"\s[–—|-]\s|:|–|—", html.unescape(str(x or "")))[0].lower()) for x in (a, b)]
    return is_pro(a) == is_pro(b) and all(k) and (k[0] == k[1] or (min(len(k[0]), len(k[1])) >= 5 and (k[0].startswith(k[1]) or k[1].startswith(k[0]))))


def _http(url, limit, timeout=60):
    import urllib.request
    with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "AGFO-WPCC/" + APP_VERSION}), timeout=timeout) as r:
        data = r.read(limit + 1)
    if len(data) > limit:
        raise ValueError("dosya çok büyük")
    return data


def _wporg(kind, slug):
    import urllib.error
    try:
        d = json.loads(_http(WPORG % (kind, kind, slug), 8 * 1024 * 1024, 30))
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            raise
        d = json.loads(exc.read(1024 * 1024) or b"{}")
    if not isinstance(d, dict) or d.get("error"):
        return {"closed": isinstance(d, dict) and d.get("error") == "closed", "name": (d or {}).get("name", "") if isinstance(d, dict) else ""}
    return d


def upstream_check():
    from concurrent.futures import ThreadPoolExecutor
    inv = jload(INVENTORY, {"sites": {}})
    want, items, closed, errors = {}, [], [], []
    for s in inv["sites"].values():
        for kind in ("plugin", "theme"):
            for slug, pl in s.get(bucket(kind), {}).items():
                if not is_own(slug, pl.get("author", "")) and re.match(r"^[a-z0-9-]+$", slug) and pl.get("name") not in PRO_PLUGINS:
                    want.setdefault((kind, slug), set()).add(pl.get("name", ""))

    def one(key):
        try:
            return key, _wporg(*key), None
        except Exception as exc:
            return key, None, str(exc)[:120]
    with ThreadPoolExecutor(4) as ex:
        for (kind, slug), d, err in ex.map(one, sorted(want)):
            if err:
                errors.append("%s: %s" % (slug, err))
                continue
            name = next((n for n in sorted(want[(kind, slug)]) if same_name(n, d.get("name"))), None)
            if not name:
                continue
            if d.get("closed"):
                closed.append({"kind": kind, "slug": slug, "name": name})
            elif d.get("version") and str(d.get("download_link", "")).startswith(WPORG_FILES):
                items.append({"kind": kind, "slug": slug, "name": name, "source": "wporg", "version": str(d["version"]), "url": d["download_link"],
                              "wp": str(d.get("requires") or ""), "php": str(d.get("requires_php") or "")})
    for name, slug in PRO_PLUGINS.items():
        got = {}
        for d, s in sorted(inv["sites"].items()):
            f = next((k for k, pl in s["plugins"].items() if pl.get("name") == name and k in s.get("active_plugins", [])), None)
            if f:
                try:
                    r = agent(s["server"], {"action": "pro", "op": "check", "site": d, "slug": f}, timeout=300)
                    if r.get("ok") and r.get("version") and (not got or vcmp(r["version"], got["version"]) > 0 or (r["pkg"] and not got["pkg"])):
                        got = {"version": r["version"], "pkg": r["pkg"], "site": d, "folder": f}
                except Exception as exc:
                    errors.append("%s: %s" % (slug, str(exc)[:120]))
        if got:
            items.append({"kind": "plugin", "slug": slug, "name": name, "source": "pro", "version": got["version"], "via": got["site"], "folder": got["folder"]})
        elif any(pl.get("name") == name for s in inv["sites"].values() for pl in s["plugins"].values()):
            errors.append("%s: sürüm okunamadı" % slug)
    if errors:  # a source that did not answer keeps yesterday's record
        bad = {x.split(":")[0] for x in errors}
        have = {(x["kind"], x["slug"]) for x in items}
        items += [x for x in jload(UPSTREAM, {}).get("items", []) if x["slug"] in bad and (x["kind"], x["slug"]) not in have]
    res = {"at": now(), "items": items, "closed": closed, "errors": errors}
    jsave(UPSTREAM, res)
    return res


def upstream_rows(inv=None):
    """Records with at least one site below the source's version. Sites whose PHP or WordPress is too old are listed as blocked."""
    inv = inv or jload(INVENTORY, {"sites": {}})
    env = {r["site"]: r for s in jload(HEALTH, {}).get("servers", {}).values() for r in s.get("sites", [])}
    out = []
    for x in jload(UPSTREAM, {}).get("items", []):
        targets, blocked = [], []
        for d, s in sorted(inv["sites"].items()):
            for slug, pl in s.get(bucket(x["kind"]), {}).items():
                hit = pl.get("name") == x["name"] if x["source"] == "pro" else slug == x["slug"] and same_name(pl.get("name"), x["name"])
                if not hit or vcmp(pl["version"], x["version"]) >= 0:
                    continue
                row = {"site": d, "folder": slug, "version": pl["version"],
                       "active": slug in s.get("active_plugins", []) if x["kind"] == "plugin" else s.get("active_theme") == slug}
                e = env.get(d, {})
                why = next(("%s %s gerekir" % (lab, x[k]) for lab, k in (("PHP", "php"), ("WordPress", "wp")) if x.get(k) and e.get(k) and vcmp(e[k], x[k]) < 0), "")
                (blocked if why else targets).append(dict(row, why=why) if why else row)
        if targets or blocked:
            out.append({"kind": x["kind"], "slug": x["slug"], "name": x["name"], "source": x["source"], "newest": UP + x["version"],
                        "newest_version": x["version"], "targets": targets, "blocked": blocked})
    return out


def upstream_find(kind, slug, ver, sites):
    row = next((r for r in upstream_rows() if r["kind"] == kind and r["slug"] == slug and r["newest"] == ver), None)
    if not row:
        raise ValueError("%s: bu sürüm artık listede yok" % slug)
    targets = [t for t in row["targets"] if t["site"] in sites]
    if len({t["site"] for t in targets}) != len(set(sites)):
        raise ValueError("%s: site listesi değişti, sayfayı yenileyin" % slug)
    return next(x for x in jload(UPSTREAM, {})["items"] if (x["kind"], x["slug"]) == (kind, slug)), targets


def upstream_fetch(x):
    """Download and check the source's package. Returns {path: bytes} without the top folder."""
    if x["source"] == "pro":
        site = jload(INVENTORY, {})["sites"][x["via"]]
        server = site["server"]
        push_agent(server)
        if site["plugins"].get(x["folder"], {}).get("version") == x["version"]:  # already there: the vendor hands out no package
            import tarfile
            r = agent(server, {"action": "pack", "site": x["via"], "slug": x["folder"], "kind": "plugin"}, timeout=400)
            if not r.get("ok"):
                raise ValueError(str(r.get("error") or "alınamadı"))
            with tarfile.open(fileobj=io.BytesIO(base64.b64decode(r["tar_b64"])), mode="r:gz") as tf:
                files = {m.name.split("/", 1)[1]: tf.extractfile(m).read() for m in tf.getmembers() if m.isfile() and "/" in m.name}
            if any(".." in f.split("/") for f in files):
                raise ValueError("paket yolu güvensiz")
            return files
        r = agent(server, {"action": "pro", "op": "pack", "site": x["via"], "slug": x["folder"]}, timeout=400)
        if not r.get("ok"):
            raise ValueError(re.sub(r"^\w+Error: ", "", str(r.get("error") or "indirilemedi")))
        raw = base64.b64decode(r["zip"])
    else:
        if not x["url"].startswith(WPORG_FILES):
            raise ValueError("kaynak adresi geçersiz")
        raw = _http(x["url"], 150 * 1024 * 1024, 180)
    files = {}
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        if sum(i.file_size for i in zf.infolist()) > 600 * 1024 * 1024:
            raise ValueError("paket çok büyük")
        names = [i for i in zf.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX/")]
        tops = {i.filename.split("/")[0] for i in names}
        if len(tops) != 1:
            raise ValueError("paket tek klasör içermiyor")
        for i in names:
            rel = i.filename.split("/", 1)[1] if "/" in i.filename else ""
            if not rel or rel.startswith("/") or ".." in rel.split("/") or "\\" in rel:
                raise ValueError("paket yolu güvensiz")
            files[rel] = zf.read(i)
    return files


def upstream_pack(x, files, folder):
    import tarfile
    tmp = tempfile.mkdtemp(prefix="dc-src-")
    try:
        root = os.path.join(tmp, folder)
        for rel, data in files.items():
            fp = os.path.join(root, rel)
            os.makedirs(os.path.dirname(fp), exist_ok=True)
            with open(fp, "wb") as fh:
                fh.write(data)
        main, h = item_main(x["kind"], root)
        if not main or h.get("version") != x["version"]:
            raise ValueError("paketteki sürüm %s, beklenen %s" % (h.get("version"), x["version"]))
        if h.get("name") != x["name"] if x["source"] == "pro" else not same_name(h.get("name"), x["name"]):
            raise ValueError("paket başka bir eklentiye ait: %s" % h.get("name"))
        digest, _ = tree_hash_dir(root)
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w:gz") as tf:
            tf.add(root, arcname=folder)
        return digest, buf.getvalue()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def upstream_deploy(it, job, say):
    x, targets = upstream_find(it["kind"], it["slug"], it["version"], it["sites"])
    job["now"] = "%s indiriliyor" % x["name"]
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    files = upstream_fetch(x)
    say("  %s %s kaynağından indirildi" % (x["name"], x["version"]))
    first = [template_site(), config()["canary"]]
    targets.sort(key=lambda t: (first.index(t["site"]) if t["site"] in first else 9, t["site"]))
    packs, b = {}, bucket(x["kind"])
    for n, t in enumerate(targets, 1):
        f, site = t["folder"], t["site"]
        if f not in packs:
            packs[f] = upstream_pack(x, files, f)
        digest, data = packs[f]
        server = jload(INVENTORY, {})["sites"][site]["server"]
        push_agent(server)
        job["now"] = site
        say("%s: %s -> %s başlıyor" % (site, t["version"], x["version"]))
        try:
            r = agent(server, {"action": "deploy", "site": site, "slug": f, "version": x["version"], "expect_hash": digest,
                               "kind": x["kind"], "backup": True}, data=data)
        except Exception as exc:
            r = {"ok": False, "error": str(exc)[:300]}
        for line in r.get("log", []):
            say("  " + line)
        job["results"].append({"site": site, "ok": bool(r.get("ok")), "rolled_back": r.get("rolled_back", False), "error": r.get("error", ""), "health": r.get("health")})
        if not r.get("ok"):
            job["errors"] = job.get("errors", 0) + 1
            left = len(targets) - n
            say("%s: BAŞARISIZ — %s.%s" % (site, r.get("error") or "; ".join((r.get("health") or {}).get("problems", [])),
                                          " Kalan %d siteye geçilmedi." % left if left else ""))
            return
        with LOCK:
            inv = jload(INVENTORY, {"sites": {}})
            inv["sites"][site][b][f].update(version=x["version"], hash=digest)
            jsave(INVENTORY, inv)
        say("%s: TAMAM" % site)


MESH_AUTO = os.path.join(STATE, "mesh-auto.json")


def mesh_auto(op="get", actor="cli"):
    """2.12.0: state of Mesh's own automatic updates. The hub's server goes first, sites copy their policy from it."""
    rows, errors = [], {}
    for server in sorted(config()["servers"], key=lambda x: x != "hetzner"):
        push_agent(server)
        r = agent(server, {"action": "mesh_auto", "op": op}, timeout=300)
        if not r.get("ok"):
            errors[server] = r.get("error", "?")
            continue
        rows += r["sites"]
    res = {"at": now(), "on": any(x["on"] for x in rows), "sites": rows, "errors": errors}
    jsave(MESH_AUTO, res)
    if op != "get":
        audit("mesh_auto", op=op, sites=rows, errors=errors, actor=actor)
        if errors or any(x["on"] is None for x in rows):
            raise ValueError("Bazı siteler yanıt vermedi: " + ", ".join(list(errors) + [x["site"] for x in rows if x["on"] is None]))
    return res


def set_archived(slugs, kind="plugin", archived=True):
    """Archive (hide from the working lists) or restore items. Files and history stay."""
    with LOCK:
        idx = index()
        b = bucket(kind)
        done = []
        for slug in slugs:
            p = idx[b].get(slug)
            if p is None:
                continue
            if archived:
                p["archived"] = True
            else:
                p.pop("archived", None)
            done.append(slug)
        jsave(INDEX, idx)
    audit("archive_flag" if archived else "unarchive", kind=kind, slugs=done)
    return done


def set_status(slug, key, status, kind="plugin"):
    if status not in ("approved", "unreviewed", "rejected"):
        raise ValueError("durum geçersiz")
    with LOCK:
        idx = index()
        idx[bucket(kind)][slug]["versions"][key]["status"] = status
        jsave(INDEX, idx)
    audit("status", kind=kind, slug=slug, version=key, status=status)


OWN_PREFIXES = ("agfo", "cmx", "agfocert")
OWN_AUTHORS = ("agfo", "cemal", "cmx")


def is_own(slug, author=""):
    a = (author or "").lower()
    return slug.startswith(OWN_PREFIXES) or any(x in a for x in OWN_AUTHORS)


MAIN_SITES = os.path.join(STATE, "main-sites.json")            # {slug: {"site": live, "dev": development or ""}}, chosen in the panel
MAIN_GUESS = os.path.join(STATE, "main-sites-guess.json")      # {slug: [live, sure, dev]}, optional suggestions


def main_site(slug, sites, saved, guess):
    """2.9.0: live (home) and development site of a plugin: the saved choice, else a suggestion."""
    if isinstance(saved.get(slug), dict):
        return {"site": saved[slug].get("site", ""), "dev": saved[slug].get("dev", ""), "saved": True, "sure": True}
    g = guess.get(slug)
    if isinstance(g, list) and len(g) >= 2:
        return {"site": g[0], "dev": g[2] if len(g) > 2 else "", "saved": False, "sure": bool(g[1])}
    if len(sites) == 1:
        return {"site": sites[0]["site"], "dev": "", "saved": False, "sure": True}
    act = [x["site"] for x in sites if x.get("active")] or [x["site"] for x in sites]
    return {"site": act[0] if act else "", "dev": "", "saved": False, "sure": False}


def save_main_sites(items, actor="cli"):
    if not isinstance(items, dict) or not items:
        raise ValueError("liste boş")
    known = set(jload(INVENTORY, {"sites": {}})["sites"])
    plugins = index()["plugins"]
    clean = {}
    for slug, v in items.items():
        if slug not in plugins:
            raise ValueError("eklenti bilinmiyor: %s" % str(slug)[:80])
        if not isinstance(v, dict):
            raise ValueError("geçersiz kayıt: %s" % slug)
        site, dev = v.get("site"), v.get("dev") or ""
        for x in (site, dev):
            if x not in known and not (x == dev == "" and x != site):
                raise ValueError("%s: site bilinmiyor" % slug)
        if dev == site:
            raise ValueError("%s: geliştirme ve canlı site aynı olamaz" % slug)
        clean[slug] = {"site": site, "dev": dev}
    with LOCK:
        cur = jload(MAIN_SITES, {})
        changed = {k: v for k, v in clean.items() if cur.get(k) != v}
        cur.update(clean)
        jsave(MAIN_SITES, cur)
    audit("main_sites", changed=changed, actor=actor)
    return {"ok": True, "saved": len(clean), "changed": len(changed)}


def newest_version(p):
    """Newest archived version that was not rejected: (key, entry, conflict). conflict: same number, different contents."""
    rows = [(k, e) for k, e in p["versions"].items() if e["status"] != "rejected"]
    if not rows:
        return None, None, False
    top = max(rows, key=lambda x: vkey(x[1]["version"]))[1]["version"]
    same = [(k, e) for k, e in rows if vcmp(e["version"], top) == 0]
    ok = [x for x in same if x[1]["status"] == "approved"]
    if len(same) > 1 and len(ok) != 1:
        return None, same[0][1], True
    k, e = ok[0] if ok else same[0]
    return (None, e, True) if e["status"] == "conflict" else (k, e, False)


def overview_rows(kind):
    idx = index()
    inv = jload(INVENTORY, {"sites": {}})
    b = bucket(kind)
    rows = []
    saved, guess = (jload(MAIN_SITES, {}), jload(MAIN_GUESS, {})) if kind == "plugin" else ({}, {})
    for slug, p in sorted(idx[b].items()):
        lk, le = latest_approved(slug, kind, idx)
        sites = []
        author = ""
        for d, s in sorted(inv["sites"].items()):
            pl = s.get(b, {}).get(slug)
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
            row = {"site": d, "version": pl["version"], "state": st}
            if kind == "theme" and s.get("active_theme") == slug:
                row["active"] = True
            elif kind == "plugin" and slug in s.get("active_plugins", []):
                row["active"] = True
            author = author or pl.get("author", "")
            sites.append(row)
        nk, ne, clash = newest_version(p)
        holders = {x["site"] for x in sites if ne and vcmp(x["version"], ne["version"]) == 0}
        behind = [x["site"] for x in sites if ne and vcmp(x["version"], ne["version"]) < 0]
        if not is_own(slug, author):  # the free and the paid edition may share a folder name
            pro = pro_by_hash(inv, b, slug)
            behind = [d for d in behind if ne["hash"] not in pro or is_pro(inv["sites"][d][b][slug].get("name")) == pro[ne["hash"]]]
        pending = [k for k, e in p["versions"].items() if e["status"] in ("unreviewed", "conflict")]
        rows.append({"kind": kind, "slug": slug, "name": p.get("name", slug), "author": author, "own": is_own(slug, author),
                     "archived": bool(p.get("archived")) or not sites, "archived_manual": bool(p.get("archived")), "latest": lk, "latest_version": le["version"] if le else None,
                     "versions": sorted(p["versions"], key=lambda k: vkey(p["versions"][k]["version"]), reverse=True),
                     "pending": pending, "sites": sites, "newest": nk, "newest_version": ne["version"] if ne else None,
                     "clash": clash, "behind": behind,
                     "trial": bool(holders) and holders <= {config()["canary"], template_site()},
                     "main": main_site(slug, sites, saved, guess) if kind == "plugin" else None})
    return rows


def overview():
    inv = jload(INVENTORY, {"sites": {}, "scanned_at": None, "errors": {}})
    return {"scanned_at": inv.get("scanned_at"), "errors": inv.get("errors", {}), "plugins": overview_rows("plugin"),
            "themes": overview_rows("theme"), "sites": sorted(inv["sites"]), "canary": config()["canary"],
            "mesh_auto": jload(MESH_AUTO, {}).get("on"), "upstream": upstream_rows(inv), "upstream_at": jload(UPSTREAM, {}).get("at")}

# ------------------------------------------------------------------ 2.0.0: Site Center
HEALTH = os.path.join(STATE, "health.json")
TOOLS = os.path.join(STATE, "tools.json")
SERVER_LABELS = {"netcup": "Netcup", "hetzner": "Hetzner"}


def _each_server(req, timeout=180):
    from concurrent.futures import ThreadPoolExecutor
    servers = list(config()["servers"].keys())

    def one(name):
        try:
            push_agent(name)
            return name, agent(name, req, timeout=timeout)
        except Exception as exc:
            return name, {"ok": False, "error": str(exc)[:300]}
    with ThreadPoolExecutor(max_workers=len(servers) or 1) as ex:
        return dict(ex.map(one, servers))


def tools(refresh=False):
    data = jload(TOOLS, {})
    if refresh or not data.get("servers"):
        res = _each_server({"action": "tools"}, timeout=60)
        data = {"at": now(), "servers": res}
        jsave(TOOLS, data)
    groups = {}
    for server, r in (data.get("servers") or {}).items():
        for t in r.get("tools") or []:
            g = groups.setdefault(t["group"], {})
            item = g.setdefault(t["label"], {"label": t["label"], "slug": t["slug"], "kind": t["kind"], "links": []})
            item["links"].append({"server": server, "label": SERVER_LABELS.get(server, server), "url": t["url"]})
    order = ["Dosya ve terminal", "Yedek", "Güvenlik", "Alan adı", "Kurulum", "Eğitim"]
    out = []
    for name in sorted(groups, key=lambda x: (order.index(x) if x in order else 99, x)):
        out.append({"group": name, "tools": sorted(groups[name].values(), key=lambda t: t["label"])})
    errors = {k: v.get("error") for k, v in (data.get("servers") or {}).items() if not v.get("ok")}
    return {"at": data.get("at"), "groups": out, "errors": errors}


def site_level(r):
    if not r.get("http") or r["http"] >= 500 or r.get("fatal_page") or r.get("ssl_error") or (r.get("ssl_days") is not None and r["ssl_days"] < 7):
        return "err"
    if r["http"] >= 400 or r.get("fatals_24h") or (r.get("ssl_days") is not None and r["ssl_days"] < 21) or (r.get("ms") or 0) > 3000:
        return "warn"
    return "ok"


def health(refresh=False):
    data = jload(HEALTH, {})
    if refresh or not data.get("servers"):
        res = _each_server({"action": "health"}, timeout=240)
        data = {"at": now(), "servers": res}
        jsave(HEALTH, data)
        bad = [r["site"] for v in res.values() for r in (v.get("sites") or []) if site_level(r) == "err"]
        audit("health", sites=sum(len(v.get("sites") or []) for v in res.values()), bad=bad)
    sites, disks, errors = [], {}, {}
    for server, r in (data.get("servers") or {}).items():
        if not r.get("ok"):
            errors[server] = r.get("error")
            continue
        disks[server] = dict(r.get("disk") or {}, label=SERVER_LABELS.get(server, server))
        for row in r.get("sites") or []:
            sites.append(dict(row, server=server, server_label=SERVER_LABELS.get(server, server), level=site_level(row)))
    sites.sort(key=lambda x: ({"err": 0, "warn": 1, "ok": 2}[x["level"]], x["site"]))
    return {"at": data.get("at"), "sites": sites, "disks": disks, "errors": errors}



# ------------------------------------------------------------------ 2.2.0: WP Control Center (yedekler, WP kur)
def _rows(req, key, timeout=120):
    rows, errors = [], {}
    for server, r in _each_server(req, timeout=timeout).items():
        if not r.get("ok"):
            errors[server] = r.get("error")
            continue
        for row in r.get(key) or []:
            rows.append(dict(row, server=server, server_label=SERVER_LABELS.get(server, server)))
    rows.sort(key=lambda x: (x["domain"].lower(), x["server"]))
    return {"rows": rows, "errors": errors}


def wpb_sites():
    return _rows({"action": "wpb_sites"}, "sites")


def wp_free():
    return _rows({"action": "wp_free"}, "sites", timeout=60)


def wpb(server, action, **kw):
    if server not in config()["servers"]:
        raise ValueError("Geçersiz sunucu")
    if action not in ("wpb_list", "wpb_job", "wpb_create", "wpb_restore"):
        raise ValueError("Geçersiz işlem")
    push_agent(server)
    r = agent(server, dict(kw, action=action), timeout=120)
    if not r.get("ok"):
        raise RuntimeError(r.get("error") or "ajan hatası")
    if action in ("wpb_create", "wpb_restore"):
        audit(action, server=server, domain=kw.get("domain"), id=r.get("id"), components=kw.get("components"))
    return r


def template_site():
    return str(config().get("template_site") or "agfo.site")


def template_info():
    """Live list of WordPress sites on both servers (a site installed a minute ago is included)."""
    src = template_site()
    live = wpb_sites()
    source = next((r for r in live["rows"] if r["domain"] == src), None)
    return {"source": src, "source_server": source["server"] if source else "", "errors": live["errors"],
            "targets": [{"domain": r["domain"], "server": r["server"], "server_label": r["server_label"]}
                        for r in live["rows"] if r["domain"] != src]}


def apply_template(target, server, parts, job, actor="panel"):
    mesh = "mesh" in parts
    parts = [p for p in parts if p in ("theme", "pages", "plugins")]
    if not parts and not mesh:
        raise ValueError("En az bir parça seçin")
    info = template_info()
    src = template_site()
    if target == src:
        raise ValueError("Şablon site kendisine uygulanamaz")
    s_srv = info["source_server"]
    t_srv = server if any(t["domain"] == target and t["server"] == server for t in info["targets"]) else ""
    if not s_srv:
        raise ValueError("Şablon site %s bulunamadı" % src)
    if not t_srv:
        raise ValueError("%s bu sunucuda WordPress sitesi olarak bulunamadı" % target)
    say = lambda m: job_log(job, m)
    skip = ["wordpress-importer", MESH] + (["agfo-safeguard"] if t_srv == "netcup" else [])  # netcup: SafeGuard kurulmaz
    say("şablon: %s (%s) → %s (%s) · %s" % (src, s_srv, target, t_srv, ", ".join(parts + (["mesh"] if mesh else []))))
    res = {}
    if parts:
        res = _tpl_copy(src, s_srv, target, t_srv, parts, skip, say)
    mesh_err = ""
    if mesh:
        try:
            mesh_setup(target, t_srv, say, actor)
        except Exception as exc:
            mesh_err = str(exc)[:300]
            say("Mesh: HATA — %s" % mesh_err)
    guard_err = ""
    if guard_master():
        try:
            guard_set(t_srv, target, "install", actor)
            say("yönetici koruması kuruldu")
        except Exception as exc:
            guard_err = str(exc)[:300]
            say("yönetici koruması: HATA — %s" % guard_err)
    failed = (res.get("failed") or []) + (["mesh"] if mesh_err else []) + (["koruma"] if guard_err else [])
    job["state"] = "partial" if failed else "done"
    job["results"] = [{"site": target, "failed": failed, "http": res.get("http")}]
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)
    audit("template", source=src, target=target, parts=parts + (["mesh"] if mesh else []), failed=failed, actor=actor)


def _tpl_copy(src, s_srv, target, t_srv, parts, skip, say):
    push_agent(s_srv)
    r = agent(s_srv, {"action": "tpl_export", "site": src, "parts": parts, "skip_plugins": skip}, timeout=900)
    if not r.get("ok"):
        raise RuntimeError("dışa aktarma: %s" % r.get("error"))
    man = r["manifest"]
    say("alındı: tema %s · %d eklenti · %d sayfa · %.1f MB" % (man.get("theme") or "—", len(man.get("plugins") or []), man.get("pages") or 0, r["size"] / 1048576.0))
    push_agent(t_srv)
    res = agent(t_srv, {"action": "tpl_import", "site": target}, data=base64.b64decode(r["tar_b64"]), timeout=1800)
    for line in res.get("log") or []:
        say(line)
    if not res.get("ok"):
        raise RuntimeError("uygulama: %s" % res.get("error"))
    if res.get("backup"):
        say("eski tema/eklentiler: %s:%s" % (t_srv, res["backup"]))
    return res



# ------------------------------------------------------------------ 2.5.0: Mesh + Fail-Safe
MESH = "agfo-update-mesh"
MESH_HUB = "agfo.app"


def mesh_setup(target, server, say, actor="panel"):
    """Install AGFO Update Mesh (with Fail-Safe) on a WordPress site, join it to the network and list it on the hub."""
    if server not in config()["servers"]:
        raise ValueError("Geçersiz sunucu")
    push_agent(server)
    st = agent(server, {"action": "mesh_state", "site": target}, timeout=120)
    if not st.get("ok"):
        raise RuntimeError("Mesh durumu: %s" % st.get("error"))
    vkey_, e = latest_approved(MESH)
    if not e:
        raise RuntimeError("arşivde onaylı Mesh sürümü yok")
    if not st.get("version") or vcmp(st["version"], e["version"]) < 0:
        say("Mesh %s kuruluyor%s" % (e["version"], " (sitede %s)" % st["version"] if st.get("version") else ""))
        r = agent(server, {"action": "deploy", "site": target, "slug": MESH, "version": e["version"], "expect_hash": e["hash"],
                           "kind": "plugin", "backup": True}, data=zip_to_targz(os.path.join(ZIPS, e["zip"]), MESH))
        for line in r.get("log") or []:
            say("  " + line)
        if not r.get("ok"):
            raise RuntimeError("Mesh kurulamadı: %s" % (r.get("error") or "; ".join((r.get("health") or {}).get("problems", []))))
    else:
        say("Mesh %s sitede var" % st["version"])
    r = agent(server, {"action": "mesh_join", "site": target}, timeout=600)
    for line in r.get("log") or []:
        say("  " + line)
    if not r.get("ok"):
        raise RuntimeError("Mesh ağa katılamadı: %s" % r.get("error"))
    hub_srv = next((x["server"] for x in wpb_sites()["rows"] if x["domain"] == MESH_HUB), "")
    if hub_srv and target != MESH_HUB:
        push_agent(hub_srv)
        h = agent(hub_srv, {"action": "mesh_trust", "hub": MESH_HUB, "host": target}, timeout=120)
        say("hub (%s): %s" % (MESH_HUB, {"added": "site eklendi", "exists": "site zaten listede"}.get(h.get("result"), h.get("error") or "?")))
    else:
        say("hub bulunamadı, site hub listesine eklenmedi")
    audit("mesh_setup", site=target, server=server, version=r.get("version"), loader=r.get("loader"), actor=actor)
    return r


def mesh_install(target, server, job, actor="panel"):
    say = lambda m: job_log(job, m)
    r = mesh_setup(target, server, say, actor)
    job["state"] = "done" if r.get("loader") else "partial"
    job["results"] = [{"site": target, "http": r.get("http")}]
    job["finished"] = now()
    jsave(os.path.join(JOBS, job["id"] + ".json"), job)

# ------------------------------------------------------------------ 2.6.0: guvenlik (yonetici korumasi)
# The guard file itself is not part of this public repository; it lives only on the server.
GUARD_FILE = os.path.join(STATE, "guard", "agfo-tsl.php")
GUARD_OPS = ("install", "enable", "disable", "remove")


def guard_master():
    try:
        with open(GUARD_FILE, "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    m = re.search(rb"^\s*\*?\s*Version:\s*([0-9.]+)", data[:2000], re.M)
    return {"data": data, "hash": hashlib.sha256(data).hexdigest(), "version": m.group(1).decode() if m else ""}


def guard_level(row, master):
    if not row.get("installed"):
        return "none"
    if row.get("off"):
        return "off"
    if master and row.get("hash") != master["hash"]:
        return "old" if row.get("version") != master["version"] else "changed"
    return "ok"


def guard_sites():
    master = guard_master()
    out = _rows({"action": "guard_state"}, "sites", timeout=60)
    for r in out["rows"]:
        r["level"] = guard_level(r, master)
    rank = {"none": 0, "off": 1, "changed": 2, "old": 3, "ok": 4}
    out["rows"].sort(key=lambda r: (rank[r["level"]], r["domain"]))
    out["version"] = master["version"] if master else ""
    return out


def guard_set(server, site, op, actor="cli"):
    if server not in config()["servers"]:
        raise ValueError("Geçersiz sunucu")
    if op not in GUARD_OPS:
        raise ValueError("Geçersiz işlem")
    master = guard_master()
    if op == "install" and not master:
        raise RuntimeError("Koruma dosyası sunucuda yok: %s" % GUARD_FILE)
    push_agent(server)
    r = agent(server, {"action": "guard_set", "site": site, "op": op}, data=master["data"] if op == "install" else None, timeout=120)
    audit("guard", server=server, site=site, op=op, ok=bool(r.get("ok")), error=r.get("error"), actor=actor)
    if not r.get("ok"):
        raise RuntimeError(r.get("error") or "ajan hatası")
    return {"ok": True, "http": r.get("http"), "level": guard_level(r.get("row") or {}, master)}


# ------------------------------------------------------------------ 2.6.0: gunluk tarama
SCAN_EVERY = 24 * 3600


def close_stale_jobs():
    """Jobs run inside the service: one still "running" when the service starts was cut off."""
    for f in os.listdir(JOBS) if os.path.isdir(JOBS) else []:
        j = jload(os.path.join(JOBS, f), {})
        if j.get("state") == "running":
            j["state"] = "failed"
            j.setdefault("log", []).append("%s yarım kaldı (servis yeniden başladı)" % time.strftime("%H:%M:%S"))
            jsave(os.path.join(JOBS, f), j)


def scan_due(t=None):
    t = time.time() if t is None else t
    try:
        return t - time.mktime(time.strptime(jload(INVENTORY, {}).get("scanned_at") or "", "%Y-%m-%d %H:%M:%S")) >= SCAN_EVERY
    except ValueError:
        return True


# ------------------------------------------------------------------ 2.4.0: kurtarma
RECOVERY = os.path.join(STATE, "recovery.json")
REC_FRESH = 60  # seconds: an older list is shown at once and checked again behind it
_REC_RUN = threading.Lock()
_REC_SAVE = threading.Lock()


def _rec_scan():
    t0 = time.time()
    res = _each_server({"action": "rec_sites"}, timeout=240)
    with _REC_SAVE:
        old = jload(RECOVERY, {})
        rows, errors = {}, {}
        for server, r in res.items():
            if not r.get("ok"):
                errors[server] = r.get("error")  # unreachable server: no row, never an old "healthy"
                continue
            for row in r.get("sites") or []:
                key = server + "|" + row["domain"]
                prev = (old.get("rows") or {}).get(key) or {}
                # an action finished while this scan was running: its result is newer
                rows[key] = prev if (prev.get("ts") or 0) > t0 else dict(row, server=server, ts=t0)
        jsave(RECOVERY, {"at": now(), "ts": time.time(), "rows": rows, "errors": errors})


def _rec_bg():
    try:
        _rec_scan()
    except Exception as exc:
        audit("bg_error", task="recovery", error=str(exc)[:300])
    finally:
        _REC_RUN.release()


def rec_sites(refresh=False, wait=False):
    """2.15.0: the saved list at once; the sites are checked in the background ("busy")."""
    data = jload(RECOVERY, {})
    if wait or not data.get("rows"):
        with _REC_RUN:
            if wait or not jload(RECOVERY, {}).get("rows"):
                _rec_scan()
    elif refresh or time.time() - (data.get("ts") or 0) > REC_FRESH:
        if _REC_RUN.acquire(blocking=False):
            threading.Thread(target=_rec_bg, daemon=True).start()
    busy = _REC_RUN.locked()
    data = jload(RECOVERY, {})
    out = {"rows": [dict(r, server_label=SERVER_LABELS.get(r["server"], r["server"])) for r in (data.get("rows") or {}).values()],
           "errors": data.get("errors") or {}, "at": data.get("at"), "busy": busy}
    rank = lambda r: (0 if r.get("fatal_page") or (r.get("http") or 0) >= 500 or not r.get("http") else (1 if r.get("mode") else (2 if r.get("fatals24") else 3)))
    out["rows"].sort(key=lambda r: (rank(r), r["domain"]))
    return out


def rec(server, action, **kw):
    if server not in config()["servers"]:
        raise ValueError("Geçersiz sunucu")
    if action not in ("rec_status", "rec_action"):
        raise ValueError("Geçersiz işlem")
    push_agent(server)
    r = agent(server, dict(kw, action=action), timeout=180)
    if not r.get("ok"):
        raise RuntimeError(r.get("error") or "ajan hatası")
    if action == "rec_action":
        row = r.pop("row", None)
        if row:
            with _REC_SAVE:
                data = jload(RECOVERY, {})
                if data.get("rows"):
                    data["rows"][server + "|" + row["domain"]] = dict(row, server=server, ts=time.time())
                    jsave(RECOVERY, data)
        audit("recovery", server=server, site=kw.get("site"), op=kw.get("op"), plugin=kw.get("plugin"), done=r.get("done"), http=r.get("http"))
    return r


# ---------------------------------------------------------------------- 2.10.0: snippets
def snip(site, op, sid=0, active=False, body=None, actor="cli"):
    inv = jload(INVENTORY, {"sites": {}})["sites"].get(site)
    if not inv:
        raise ValueError("site bilinmiyor")
    push_agent(inv["server"])
    data = json.dumps(body).encode() if op == "save" else None
    r = agent(inv["server"], {"action": "snip", "site": site, "op": op, "id": int(sid or 0), "active": bool(active)}, data=data, timeout=300)
    if op not in ("list", "get"):
        audit("snippet", op=op, site=site, id=r.get("id") or sid, active=bool(active), ok=bool(r.get("ok")), error=r.get("error", ""),
              title=(body or {}).get("title", ""), sha256=hashlib.sha256(str((body or {}).get("code", "")).encode()).hexdigest() if body else "", actor=actor)
    if not r.get("ok") and not r.get("undone"):
        raise ValueError(re.sub(r"^(ValueError|RuntimeError): ", "", str(r.get("error") or "ajan hatası")))
    return r


# ---------------------------------------------------------------------- 2.11.0: snippet library
LIB = os.path.join(STATE, "snippet-library")
LIB_INDEX = os.path.join(LIB, "index.json")
LIB_ID = re.compile(r"^[a-f0-9]{12}$")


def _lib_file(i):
    if not LIB_ID.match(str(i or "")):
        raise ValueError("kayıt geçersiz")
    return os.path.join(LIB, i + ".php")


def lib_list():
    return sorted((dict(v, id=k) for k, v in jload(LIB_INDEX, {}).items()), key=lambda x: x["title"].lower())


def lib_get(i):
    path, row = _lib_file(i), jload(LIB_INDEX, {}).get(i)
    if not row:
        raise ValueError("kayıt bulunamadı")
    with open(path, encoding="utf-8", newline="") as fh:
        return dict(row, id=i, code=fh.read())


def lib_put(data, actor="cli"):
    """Add or update one entry. Only given fields change on an existing entry."""
    i = data.get("id") or hashlib.sha256(os.urandom(16)).hexdigest()[:12]
    path = _lib_file(i)
    with LOCK:
        idx = jload(LIB_INDEX, {})
        old = idx.get(i)
        if data.get("id") and not old:
            raise ValueError("kayıt bulunamadı")
        row = dict(old or {"desc": "", "cat": "Diğer", "shelf": "library", "location": "functions", "sources": [], "added": now()})
        for k, n in (("title", 200), ("desc", 300), ("cat", 40)):
            if data.get(k) is not None:
                row[k] = str(data[k]).strip()[:n]
        for k, ok in (("shelf", ("library", "archive")), ("location", ("functions", "header", "footer"))):
            if data.get(k) is not None:
                if data[k] not in ok:
                    raise ValueError("değer geçersiz")
                row[k] = data[k]
        code = data.get("code")
        if not row.get("title") or (not old and not str(code or "").strip()):
            raise ValueError("Ad ve kod gerekli")
        os.makedirs(LIB, mode=0o700, exist_ok=True)
        if code is not None:
            fd = os.open(path + ".tmp", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8", newline="") as fh:
                fh.write(str(code))
            os.replace(path + ".tmp", path)
            row["size"] = len(str(code).encode())
        row["updated"] = now()
        idx[i] = row
        jsave(LIB_INDEX, idx)
    audit("library_put", id=i, title=row["title"], shelf=row["shelf"], actor=actor)
    return {"ok": True, "id": i}


def lib_delete(i, actor="cli"):
    path = _lib_file(i)
    with LOCK:
        idx = jload(LIB_INDEX, {})
        row = idx.pop(i, None)
        if not row:
            raise ValueError("kayıt bulunamadı")
        jsave(LIB_INDEX, idx)
        if os.path.exists(path):
            os.unlink(path)
    audit("library_delete", id=i, title=row["title"], actor=actor)
    return {"ok": True}


# ---------------------------------------------------------------------- CLI
# ---------------------------------------------------------------------- 2.19.0: memberships
# People and rights live here; the site keeps its own copy, so it works while the panel is down.
UYE = os.path.join(STATE, "uyelik.json")            # {"owners": [], "locked": {site: [emails]}, "main": [], "people": {email: {...}}}
UYE_SITES = os.path.join(STATE, "uyelik-sites.json")
UYE_GUARD = os.path.join(STATE, "agfo-uyelik.php")
UYE_FEATURES = {"yazi": "Yazılar", "sayfa": "Sayfalar", "medya": "Ortam"}
EMAIL_RE = re.compile(r"^[a-z0-9][a-z0-9._%+-]{0,62}@[a-z0-9.-]+\.[a-z]{2,}$")
_UYE_LOCK = threading.RLock()


def _uye_power():
    """Plugins that amount to full control; the list has one home: the file that enforces it."""
    try:
        with open(UYE_GUARD, encoding="utf-8") as fh:
            m = re.search(r"const POWER = array\((.*?)\);", fh.read(), re.S)
    except OSError:
        return []
    return re.findall(r"'([a-z0-9-]+)'", m.group(1)) if m else []


def _uye_db():
    d = jload(UYE, {})
    for k, v in (("owners", []), ("locked", {}), ("main", []), ("people", {})):
        d.setdefault(k, v)
    return d


def _uye_mails(p, email):
    return [email] + [a for a in p.get("aliases") or [] if a != email]


def uye_state(refresh=False):
    db = _uye_db()
    cache = jload(UYE_SITES, {})
    if refresh or not cache.get("rows"):
        emails = sorted({m for e, p in db["people"].items() for m in _uye_mails(p, e)} | set(db["owners"]))
        for srv in config()["servers"]:
            push_agent(srv)
        r = _rows({"action": "uye", "op": "state", "emails": emails}, "sites", timeout=300)
        cache = {"at": now(), "rows": r["rows"], "errors": r.get("errors") or {}}
        jsave(UYE_SITES, cache)
    main = db["main"]
    rows = sorted(cache["rows"], key=lambda r: (main.index(r["domain"]) if r["domain"] in main else 99, r["domain"]))
    return {"at": cache.get("at"), "errors": cache.get("errors") or {}, "sites": rows, "people": db["people"], "owners": db["owners"],
            "locked": db["locked"], "main": main, "power": _uye_power(), "features": UYE_FEATURES}


def _uye_server(site):
    for r in jload(UYE_SITES, {}).get("rows") or []:
        if r["domain"] == site:
            return r["server"]
    raise ValueError("site bilinmiyor")


def _uye_store_user(site, user, guard=None):
    """The list shows the change without asking fifteen sites again."""
    c = jload(UYE_SITES, {})
    for r in c.get("rows") or []:
        if r["domain"] == site:
            if user:
                r["users"] = [u for u in r["users"] if u["id"] != user["id"]] + [user]
            if guard:
                r["guard"] = guard
    jsave(UYE_SITES, c)


def uye_do(data, actor="cli"):
    op = str(data.get("op") or "")
    if op == "refresh":
        return uye_state(True)
    email = str(data.get("email") or "").strip().lower()
    if not EMAIL_RE.match(email):
        raise ValueError("E-posta geçersiz")
    with _UYE_LOCK:
        db = _uye_db()
        if email in db["owners"]:
            raise ValueError("Bu hesap site sahibidir, kısıtlanmaz")
        p = db["people"].get(email)
        if op == "person":
            al = sorted({str(a).strip().lower() for a in data.get("aliases") or [] if str(a).strip()} - {email})
            taken = {m for e, q in db["people"].items() if e != email for m in _uye_mails(q, e)} | set(db["owners"])
            if any(not EMAIL_RE.match(a) for a in al):
                raise ValueError("Diğer e-posta geçersiz")
            if taken & set([email] + al):
                raise ValueError("Bu e-posta başka bir kişide kayıtlı")
            if data.get("new") and p:
                raise ValueError("Bu kişi zaten var")
            name = re.sub(r"\s+", " ", str(data.get("name") or "")).strip()[:80]
            if not name:
                raise ValueError("Ad gerekli")
            db["people"][email] = dict(p or {"sites": {}}, name=name, aliases=al)
            jsave(UYE, db)
            audit("uyelik", op=op, email=email, actor=actor)
            return {"ok": True}
        if not p:
            raise ValueError("Kişi bulunamadı")
        if op == "forget":
            if any(x.get("on") for x in p["sites"].values()):
                raise ValueError("Önce bütün siteleri kapatın")
            del db["people"][email]
            jsave(UYE, db)
            audit("uyelik", op=op, email=email, actor=actor)
            return {"ok": True}
        site = str(data.get("site") or "")
        srv = _uye_server(site)
        mails = _uye_mails(p, email)
        if op in ("set", "undo") and site in db["locked"] and data.get("on", True) and not set(mails) & set(db["locked"][site]):
            raise ValueError("%s kişisel sitedir, başkasına açılmaz" % site)
        req = {"action": "uye", "op": op, "site": site, "emails": mails, "owners": db["owners"]}
        body = None
        if op == "set":
            pl = sorted({str(x) for x in data.get("plugins") or []})
            power = sorted(set(_uye_power()) & set(pl) - set((p["sites"].get(site) or {}).get("plugins") or []))
            if data.get("on") and power and data.get("confirm") is not True:
                raise ValueError("Onay gerekli: %s" % ", ".join(power))
            until = int(data.get("until") or 0)
            req.update(on=bool(data.get("on")), name=p["name"], plugins=pl, features=[f for f in data.get("features") or [] if f in UYE_FEATURES], until=until)
            if req["on"]:
                try:
                    with open(UYE_GUARD, "rb") as fh:
                        body = fh.read()
                except OSError:
                    raise RuntimeError("Üyelik dosyası sunucuda yok: %s" % UYE_GUARD)
        elif op not in ("undo", "link"):
            raise ValueError("işlem geçersiz")
        push_agent(srv)
        r = agent(srv, req, data=body, timeout=180)
        audit("uyelik", op=op, email=email, site=site, on=req.get("on"), plugins=req.get("plugins"), features=req.get("features"), until=req.get("until"),
              ok=bool(r.get("ok")), error=r.get("error", ""), actor=actor)
        if not r.get("ok"):
            raise ValueError(re.sub(r"^(ValueError|RuntimeError): ", "", str(r.get("error") or "ajan hatası")))
        if op == "link":
            return {"ok": True, "url": r["url"]}
        if op == "set":
            p["sites"][site] = {k: req[k] for k in ("on", "plugins", "features", "until")}
        else:
            p["sites"].pop(site, None)
        jsave(UYE, db)
        _uye_store_user(site, r.get("user"), hashlib.sha256(body).hexdigest() if body else None)
        return {"ok": True, "new": bool(r.get("new"))}


# ---------------------------------------------------------------------- 2.21.0: sign-in only from AGFO Remote computers
PASS_DB = os.path.join(STATE, "erisim.json")          # {"blocked": [machine id]}
RMT_GATE = "/opt/agfo-remote/gate/gate.json"
PASS_KEEP = 15 * 60                                    # a short disconnection does not close the door
_PASS = {"sent": {}, "at": {}, "error": "", "seen": 0}


def pass_machines():
    """Computers known to AGFO Remote. They proved the team key; the address is that of their connection."""
    with open(RMT_GATE, encoding="utf-8") as fh:
        g = json.load(fh)
    rq = urllib.request.Request("http://127.0.0.1:%d/hub/internal/list" % int(g.get("hub_port") or 18132), headers={"X-AGFO-Internal": g["token"]})
    with urllib.request.urlopen(rq, timeout=5) as r:
        rows = json.load(r)
    blocked = set(jload(PASS_DB, {}).get("blocked") or [])
    out = []
    for m in rows:
        fresh = bool(m.get("online")) or time.time() - float(m.get("last") or 0) / 1000 < PASS_KEEP
        out.append({"id": m["id"], "name": m.get("name") or "", "host": m.get("host") or "", "ip": m.get("ip") or "", "online": bool(m.get("online")),
                    "last": int(float(m.get("last") or 0) / 1000), "blocked": m["id"] in blocked, "open": fresh and m["id"] not in blocked and pass_ip(m.get("ip")) != ""})
    return out


def pass_ip(v):
    """A public IPv4 address that is not one of our servers, or ''. Tailscale and local addresses have their own rule."""
    try:
        a = ipaddress.ip_address(str(v or "").replace("::ffff:", ""))
    except ValueError:
        return ""
    if a.version != 4 or not a.is_global or str(a) in (config().get("own_ips") or []):
        return ""
    return str(a)


def pass_tick():
    rows = pass_machines()
    _PASS["seen"] = time.time()
    ips = sorted({pass_ip(m["ip"]) for m in rows if m["open"]})
    err = ""
    for server in config()["servers"]:
        if _PASS["sent"].get(server) == ips and time.time() - _PASS["at"].get(server, 0) < 300:
            continue
        try:
            push_agent(server)
            r = agent(server, {"action": "pass", "ips": ips}, timeout=40)
            if not r.get("ok"):
                raise AgentError(r.get("error") or "ajan hatası")
            if _PASS["sent"].get(server) != ips:
                audit("erisim", server=server, ips=ips, names=[m["name"] for m in rows if m["open"]])
            _PASS["sent"][server], _PASS["at"][server] = ips, time.time()
        except Exception as exc:
            err = "%s: %s" % (server, str(exc)[:200])
    _PASS["error"] = err


def pass_loop():
    while True:
        try:
            if os.path.isfile(RMT_GATE):
                pass_tick()
        except Exception as exc:
            _PASS["error"] = str(exc)[:200]
        time.sleep(5)


def pass_state():
    return {"rows": sorted(pass_machines(), key=lambda m: (not m["online"], m["blocked"], m["name"].lower())), "error": _PASS["error"]}


def pass_block(mid, on, actor="cli"):
    if mid not in [m["id"] for m in pass_machines()]:
        raise ValueError("Bilgisayar bulunamadı")
    d = jload(PASS_DB, {})
    d["blocked"] = sorted((set(d.get("blocked") or []) | {mid}) if on else set(d.get("blocked") or []) - {mid})
    jsave(PASS_DB, d)
    audit("erisim_engel", id=mid, on=bool(on), actor=actor)
    return {"ok": True}


def cli(argv=None):
    ap = argparse.ArgumentParser(prog="agfo-deploy", description="AGFO Deploy Center")
    sub = ap.add_subparsers(dest="cmd")
    sub.add_parser("scan", help="iki sunucuyu tara, yeni sürümleri arşive al")
    a = sub.add_parser("list", help="eklentiler/temalar ve sitelerdeki sürümler")
    a.add_argument("--theme", action="store_true", help="temaları listele")
    for name in ("show", "plan", "deploy", "rollback", "approve", "reject", "remove"):
        a = sub.add_parser(name)
        a.add_argument("slug")
        a.add_argument("--theme", action="store_true", help="eklenti yerine tema")
        if name == "remove":
            a.add_argument("--sites", required=True)
            a.add_argument("--yes", action="store_true")
        if name in ("plan", "deploy"):
            a.add_argument("--version")
            a.add_argument("--sites")
        if name == "deploy":
            a.add_argument("--yes", action="store_true")
        if name == "rollback":
            a.add_argument("site")
            a.add_argument("--backup")
        if name in ("approve", "reject"):
            a.add_argument("version")
    a = sub.add_parser("upload", help="eklenti ya da tema ZIP'ini doğrula ve arşive al (onaylı)")
    a.add_argument("zip")
    sub.add_parser("jobs")
    a = sub.add_parser("guard", help="yönetici koruması: durum ya da işlem")
    a.add_argument("op", nargs="?", choices=GUARD_OPS)
    a.add_argument("--server")
    a.add_argument("--site")
    a = sub.add_parser("access", help="paneli kim açabilir: tailscale = yalnız kişisel Tailscale cihazları, all = herkes (şifreyle)")
    a.add_argument("mode", nargs="?", choices=("tailscale", "all"))
    a.add_argument("--deny", help="sunucuların Tailscale adresleri, virgülle")
    sub.add_parser("serve")
    sub.add_parser("version")
    args = ap.parse_args(argv)
    kind = "theme" if getattr(args, "theme", False) else "plugin"
    sites = args.sites.split(",") if getattr(args, "sites", None) else None
    if args.cmd == "version":
        print(APP_VERSION)
    elif args.cmd == "scan":
        inv = scan()
        print("tarama: %d site, hata: %s" % (len(inv["sites"]), inv["errors"] or "yok"))
    elif args.cmd == "list":
        o = overview()
        print("son tarama:", o["scanned_at"])
        for r in o["themes" if kind == "theme" else "plugins"]:
            marks = " ".join("%s=%s%s%s" % (s["site"], s["version"], {"current": "", "older": "↓", "newer": "↑", "differs": "≠", "unknown": "?"}[s["state"]], "*" if s.get("active") else "") for s in r["sites"])
            print("%-40s %-10s %s%s" % (r["slug"], r["latest_version"] or "-", marks, ("  [bekleyen: %s]" % ",".join(r["pending"])) if r["pending"] else ""))
    elif args.cmd == "show":
        print(json.dumps(index()[bucket(kind)].get(args.slug), indent=2, ensure_ascii=False))
    elif args.cmd == "upload":
        r = upload(open(args.zip, "rb").read(), os.path.basename(args.zip), "cli")
        r.pop("entry", None)
        print(json.dumps(r, indent=2, ensure_ascii=False))
    elif args.cmd == "plan":
        p = plan(args.slug, args.version, sites, kind)
        print("%s %s %s" % (kind, p["slug"], p["version"]))
        for t in p["targets"]:
            print("  -> %s (%s, şu an %s)%s" % (t["site"], t["server"], t["from"], " [aktif tema]" if t.get("active") else ""))
        for s in p["skipped"]:
            print("  atla %s: %s" % (s["site"], s["reason"]))
    elif args.cmd == "deploy":
        p = plan(args.slug, args.version, sites, kind)
        if not args.yes:
            print("hedefler: %s\nonay için --yes ekleyin" % ", ".join(t["site"] for t in p["targets"]))
            return 2
        job = deploy(args.slug, args.version, sites, actor="cli", kind=kind)
        return 0 if job["state"] == "done" else 1
    elif args.cmd == "rollback":
        print(json.dumps(rollback(args.slug, args.site, args.backup, kind=kind), indent=2, ensure_ascii=False))
    elif args.cmd == "remove":
        if not args.yes:
            print("kaldırılacak siteler: %s\nonay için --yes ekleyin" % ", ".join(sites))
            return 2
        job = remove(args.slug, sites, kind, actor="cli")
        return 0 if job["state"] == "done" else 1
    elif args.cmd in ("approve", "reject"):
        set_status(args.slug, args.version, "approved" if args.cmd == "approve" else "rejected", kind)
        print("ok")
    elif args.cmd == "jobs":
        for f in sorted(os.listdir(JOBS) if os.path.isdir(JOBS) else [], reverse=True)[:20]:
            j = jload(os.path.join(JOBS, f), {})
            print(j.get("id"), j.get("kind"), j.get("item_kind", "plugin"), j.get("slug"), j.get("version"), j.get("state"))
    elif args.cmd == "guard":
        if args.op:
            print(json.dumps(guard_set(args.server, args.site, args.op), ensure_ascii=False))
        else:
            g = guard_sites()
            print("sürüm:", g["version"] or "yok", "hata:", g["errors"] or "yok")
            for r in g["rows"]:
                print("%-8s %-10s %-24s %-8s %s" % (r["level"], r["server"], r["domain"], r["version"], r["loader"] or "-"))
    elif args.cmd == "access":
        p = os.path.join(STATE, "panel-config.json")
        c = jload(p, {})
        if args.mode:
            c["ts_only"] = args.mode == "tailscale"
            if args.deny is not None:
                import ipaddress
                c["ts_deny"] = [str(ipaddress.ip_address(x.strip())) for x in args.deny.split(",") if x.strip()]
            jsave(p, c)
            audit("access", mode=args.mode)
        print("tailscale" if c.get("ts_only") else "all")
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
