"""AGFO server cleanup: disk cleanup, leftover (orphan) finder, app remover, retire archive.

Nothing is deleted by the leftover finder or the app remover: items are moved to
/root/agfo-retired/clean-<time>/ with a restore record, so every step can be undone.
Only "purge" (archive) and the disk cleanup actions delete for good, and both need an explicit confirmation.
Python 3.8 compatible; standard library only.
"""
import glob
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time

RETIRED = "/root/agfo-retired"
SELF = "agfo-app-store"
CYBERCP = "/usr/local/CyberCP"
CONF = "/opt/agfo-app-store/config/clean.json"
UNIT_DIRS = ("/etc/systemd/system", "/lib/systemd/system", "/usr/lib/systemd/system")
TEXT_EXT = {".py", ".sh", ".php", ".json", ".conf", ".service", ".timer", ".path", ".html", ".ini", ".env",
            ".txt", ".cfg", ".yml", ".yaml", ".toml", ".js", ".socket", ""}
SKIP_DIRS = {"vendor", "node_modules", ".git", "__pycache__", "venv", ".venv", "models", "cache", ".cache", "logs",
             "log", "work", "trash", "tmp", "backups", "spool", "inbox", "results", "static", "assets", "dist"}
MANUAL_HINT = ("-update", "-deploy", "-retire", "retire-", "-pkg", "-menu", "-trace", "-migrator", "-login", "-status", "-test", "-manage", "-dump", "-hide")
STD_PORTS = {"20", "21", "22", "25", "53", "80", "110", "143", "443", "465", "587", "993", "995", "7080", "8090",
             "3306", "8888", "41641"}
FRAMEWORK = {"/etc/agfo", "/var/lib/agfo", "/var/lib/agfo/installed", "/var/lib/agfo/menu.d", "/var/lib/agfo/packages",
             "/var/lib/agfo/server.json"}
DISK_ITEMS = ("journal", "packages", "tmp", "fm_downloads", "runner_work", "old_logs", "docker_images", "docker_build")
DISK_LABELS = {"journal": "Sistem günlükleri (500 MB'a indir)", "packages": "Paket önbelleği",
               "tmp": "7 günden eski geçici dosyalar", "fm_downloads": "File Manager indirmeleri (2 günden eski)",
               "runner_work": "Package Runner çalışma klasörleri (7 günden eski)",
               "old_logs": "14 günden eski döndürülmüş günlükler", "docker_images": "Kullanılmayan Docker imajları",
               "docker_build": "Docker derleme önbelleği"}


class CleanError(Exception):
    pass


# ------------------------------------------------------------------ yardımcılar
def _run(argv, timeout=60):
    try:
        p = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=timeout)
        return p.returncode, p.stdout.decode("utf-8", "replace").strip()
    except FileNotFoundError:
        return 127, "komut yok: %s" % argv[0]
    except subprocess.TimeoutExpired:
        return 124, "zaman aşımı"


def _size(path, older_days=None, files_only=False):
    """Bytes under path (optionally only files older than N days). Never follows links."""
    total, cut = 0, (time.time() - older_days * 86400) if older_days else None
    try:
        if os.path.islink(path):
            return 0
        if os.path.isfile(path):
            st = os.lstat(path)
            return st.st_size if (cut is None or st.st_mtime < cut) else 0
        for root, dirs, files in os.walk(path):
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(root, d))]
            for f in files:
                try:
                    st = os.lstat(os.path.join(root, f))
                except OSError:
                    continue
                if (cut is None or st.st_mtime < cut) and not os.path.islink(os.path.join(root, f)):
                    total += st.st_size
    except OSError:
        pass
    return total


def _newest(path, cap=5000):
    newest, n = 0, 0
    for root, dirs, files in os.walk(path):
        for f in files:
            try:
                newest = max(newest, os.lstat(os.path.join(root, f)).st_mtime)
            except OSError:
                pass
            n += 1
            if n > cap:
                return newest
    return newest


def _read(path, limit=256 * 1024):
    try:
        if os.path.getsize(path) > limit:
            return ""
        with open(path, "rb") as fh:
            data = fh.read()
        if b"\0" in data[:4096]:
            return ""
        return data.decode("utf-8", "replace")
    except OSError:
        return ""


def _fid(kind, path):
    return hashlib.sha1(("%s|%s" % (kind, path)).encode()).hexdigest()[:16]


def _now():
    return time.strftime("%Y%m%d-%H%M%S")


def _audit(action, detail):
    try:
        import store
        store.audit(action, detail)
    except Exception:
        pass


# ------------------------------------------------------------------ disk
def _pkg_cache():
    for p in ("/var/cache/apt/archives", "/var/cache/dnf", "/var/cache/yum"):
        if os.path.isdir(p):
            return p
    return ""


def _docker():
    if not shutil.which("docker"):
        return None
    rc, out = _run(["docker", "system", "df", "--format", "{{.Type}}\t{{.Reclaimable}}"], 30)
    return out if rc == 0 else None


def _old_logs():
    out = []
    cut = time.time() - 14 * 86400
    for base in ("/var/log", "/usr/local/lsws/logs"):
        for root, dirs, files in os.walk(base):
            for f in files:
                if re.search(r"(\.gz|\.xz|\.bz2|\.zst|\.\d+)$", f):
                    p = os.path.join(root, f)
                    try:
                        st = os.lstat(p)
                    except OSError:
                        continue
                    if st.st_mtime < cut and not os.path.islink(p):
                        out.append((p, st.st_size))
    return out


def _runner_work():
    base = "/var/lib/agfo-package-runner/work"
    cut = time.time() - 7 * 86400
    out = []
    try:
        for e in os.scandir(base):
            if e.is_dir(follow_symlinks=False) and e.stat(follow_symlinks=False).st_mtime < cut:
                out.append(e.path)
    except OSError:
        pass
    return out


def disk_status():
    du = shutil.disk_usage("/")
    rc, jtxt = _run(["journalctl", "--disk-usage"], 30)
    m = re.search(r"take up ([\d.]+)([KMGT]?)", jtxt or "")
    jbytes = 0
    if m:
        jbytes = int(float(m.group(1)) * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3, "T": 1024 ** 4}[m.group(2)])
    items = {
        "journal": max(0, jbytes - 500 * 1024 ** 2),
        "packages": _size(_pkg_cache()) if _pkg_cache() else 0,
        "tmp": _size("/tmp", 7) + _size("/var/tmp", 7),
        "fm_downloads": _size("/var/lib/agfo-file-manager/downloads", 2),
        "runner_work": sum(_size(p) for p in _runner_work()),
        "old_logs": sum(s for _, s in _old_logs()),
    }
    dk = _docker()
    if dk is not None:
        rec = {}
        for line in dk.splitlines():
            parts = line.split("\t")
            if len(parts) == 2:
                rec[parts[0]] = parts[1]
        items["docker_images"] = rec.get("Images", "")
        items["docker_build"] = rec.get("Build Cache", "")
    retired = _size(RETIRED) if os.path.isdir(RETIRED) else 0
    return {"disk": {"total": du.total, "used": du.used, "free": du.free}, "journal_total": jbytes,
            "items": [{"id": k, "label": DISK_LABELS[k], "size": items[k]} for k in DISK_ITEMS if k in items],
            "retired": retired, "schedule": schedule_get()}


def _rm_tree_old(base, days):
    cut, freed = time.time() - days * 86400, 0
    for root, dirs, files in os.walk(base, topdown=False):
        for f in files:
            p = os.path.join(root, f)
            try:
                st = os.lstat(p)
                if st.st_mtime < cut and (os.path.isfile(p) or os.path.islink(p)):
                    os.remove(p)
                    freed += st.st_size if not os.path.islink(p) else 0
            except OSError:
                pass
    return freed


def disk_clean(items):
    items = [i for i in (items or []) if i in DISK_ITEMS]
    if not items:
        raise CleanError("Temizlenecek öğe seçin")
    results = []
    for it in items:
        before = shutil.disk_usage("/").used
        note = ""
        if it == "journal":
            rc, note = _run(["journalctl", "--vacuum-size=500M"], 300)
        elif it == "packages":
            if shutil.which("apt-get"):
                rc, note = _run(["apt-get", "clean"], 300)
            elif shutil.which("dnf"):
                rc, note = _run(["dnf", "clean", "packages"], 300)
            else:
                rc, note = _run(["yum", "clean", "packages"], 300)
        elif it == "tmp":
            for base in ("/tmp", "/var/tmp"):
                for root, dirs, files in os.walk(base):
                    dirs[:] = [d for d in dirs if not d.startswith(("systemd-private-", ".X11", ".ICE"))]
                    for f in files:
                        p = os.path.join(root, f)
                        try:
                            st = os.lstat(p)
                            if st.st_mtime < time.time() - 7 * 86400 and os.path.isfile(p) and not os.path.islink(p):
                                os.remove(p)
                        except OSError:
                            pass
            rc = 0
        elif it == "fm_downloads":
            _rm_tree_old("/var/lib/agfo-file-manager/downloads", 2)
            rc = 0
        elif it == "runner_work":
            for p in _runner_work():
                shutil.rmtree(p, ignore_errors=True)
            rc = 0
        elif it == "old_logs":
            for p, _ in _old_logs():
                try:
                    os.remove(p)
                except OSError:
                    pass
            rc = 0
        elif it == "docker_images":
            rc, note = _run(["docker", "image", "prune", "-f"], 600)
        elif it == "docker_build":
            rc, note = _run(["docker", "builder", "prune", "-f"], 600)
        freed = max(0, before - shutil.disk_usage("/").used)
        results.append({"id": it, "label": DISK_LABELS[it], "ok": rc == 0, "freed": freed, "note": (note or "")[-300:]})
    _audit("clean_disk", {"items": items, "freed": sum(r["freed"] for r in results)})
    return {"results": results, "status": disk_status()}


def schedule_get():
    try:
        with open(CONF, encoding="utf-8") as fh:
            c = json.load(fh)
    except (OSError, ValueError):
        c = {}
    on = os.path.isfile("/etc/systemd/system/agfo-app-store-clean.timer")
    return {"enabled": on, "items": [i for i in c.get("items", []) if i in DISK_ITEMS], "last": c.get("last")}


def schedule_set(enabled, items):
    items = [i for i in (items or []) if i in DISK_ITEMS and not i.startswith("docker")]
    os.makedirs(os.path.dirname(CONF), exist_ok=True)
    cur = schedule_get()
    with open(CONF, "w", encoding="utf-8") as fh:
        json.dump({"items": items, "last": cur.get("last")}, fh)
    unit, timer = "/etc/systemd/system/agfo-app-store-clean.service", "/etc/systemd/system/agfo-app-store-clean.timer"
    if enabled and items:
        py = sys.executable or "/usr/bin/python3"
        with open(unit, "w") as fh:
            fh.write("[Unit]\nDescription=AGFO haftalık disk temizliği\n\n[Service]\nType=oneshot\nNice=10\nIOSchedulingClass=idle\n"
                     "ExecStart=%s %s auto\n" % (py, os.path.abspath(__file__)))
        with open(timer, "w") as fh:
            fh.write("[Unit]\nDescription=AGFO haftalık disk temizliği\n\n[Timer]\nOnCalendar=Sun *-*-* 04:20\n"
                     "RandomizedDelaySec=20min\nPersistent=true\n\n[Install]\nWantedBy=timers.target\n")
        _run(["systemctl", "daemon-reload"])
        _run(["systemctl", "enable", "--now", "agfo-app-store-clean.timer"])
    else:
        _run(["systemctl", "disable", "--now", "agfo-app-store-clean.timer"])
        for p in (unit, timer):
            if os.path.isfile(p):
                os.remove(p)
        _run(["systemctl", "daemon-reload"])
    _audit("clean_schedule", {"enabled": bool(enabled and items), "items": items})
    return schedule_get()


def auto():
    s = schedule_get()
    if not s["items"]:
        return
    r = disk_clean(s["items"])
    try:
        with open(CONF, encoding="utf-8") as fh:
            c = json.load(fh)
    except (OSError, ValueError):
        c = {}
    c["last"] = {"time": int(time.time()), "freed": sum(x["freed"] for x in r["results"])}
    with open(CONF, "w", encoding="utf-8") as fh:
        json.dump(c, fh)


# ------------------------------------------------------------------ envanter
class Corpus(object):
    """Text of every file that can refer to an AGFO component (units, cron, sudoers, helpers, app code, panel code)."""

    def __init__(self):
        self.docs = []      # (path, text)
        seen = set()

        def add(p):
            rp = os.path.realpath(p)
            if rp in seen or not os.path.isfile(p) or re.search(r"\.(bak|orig)|agfo-bak|\.old$|\.clobbered", p):
                return
            seen.add(rp)
            t = _read(p)
            if t:
                self.docs.append((p, t))
        for d in UNIT_DIRS:
            for p in glob.glob(d + "/*") + glob.glob(d + "/*.d/*"):
                if "agfo" in p or p.endswith((".service", ".timer")) and "agfo" in _read(p, 65536):
                    add(p)
        for p in glob.glob("/etc/cron.d/*") + glob.glob("/var/spool/cron/crontabs/*") + glob.glob("/var/spool/cron/*") + \
                glob.glob("/etc/sudoers.d/*") + glob.glob("/usr/local/sbin/*") + glob.glob("/usr/local/bin/*") + \
                glob.glob("/etc/agfo/*") + glob.glob("/var/lib/agfo/installed/*.json") + glob.glob("/var/lib/agfo/menu.d/*.json") + \
                glob.glob("/usr/local/lsws/conf/vhosts/*/vhost.conf") + ["/usr/local/lsws/conf/httpd_config.conf",
                 CYBERCP + "/CyberCP/settings.py", CYBERCP + "/CyberCP/urls.py",
                 CYBERCP + "/baseTemplate/templates/baseTemplate/index.html"]:
            add(p)
        count = 0
        for base in glob.glob("/opt/*") + glob.glob(CYBERCP + "/agfo*"):
            if not os.path.isdir(base) or os.path.islink(base):
                continue
            for root, dirs, files in os.walk(base):
                dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
                for f in files:
                    if os.path.splitext(f)[1].lower() in TEXT_EXT:
                        add(os.path.join(root, f))
                        count += 1
                if count > 25000:
                    break

    def refs(self, needles, exclude=(), skip=None, limit=6):
        """Paths of documents containing any needle as a whole name (not part of a longer name)."""
        res = []
        for path, text in self.docs:
            if any(path == e or path.startswith(e.rstrip("/") + "/") for e in exclude if e):
                continue
            if skip and skip(path):
                continue
            if any(_has(text, n) for n in needles):
                res.append(path)
                if len(res) >= limit:
                    break
        return res


NAMECH = set("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-")


def _has(text, needle):
    """needle occurs in text and is not glued to a longer name on either side."""
    i = text.find(needle)
    while i >= 0:
        before = text[i - 1] if i > 0 else " "
        after = text[i + len(needle)] if i + len(needle) < len(text) else " "
        if (needle[0] not in NAMECH or before not in NAMECH) and (needle[-1] not in NAMECH or after not in NAMECH):
            return True
        i = text.find(needle, i + 1)
    return False


def _name_rx(name):
    return r"(?<![A-Za-z0-9_-])" + re.escape(name) + r"(?![A-Za-z0-9_-])"


def _path_rx(path):
    return re.escape(path) + r"(?![A-Za-z0-9_-])"


def _units():
    out = {}
    rc, txt = _run(["systemctl", "list-units", "--all", "--no-legend", "--no-pager", "--plain", "agfo*"])
    for line in txt.splitlines():
        p = line.split(None, 4)
        if len(p) >= 4:
            out[p[0]] = {"load": p[1], "active": p[2], "sub": p[3]}
    rc, txt = _run(["systemctl", "list-unit-files", "--no-legend", "--no-pager", "agfo*"])
    for line in txt.splitlines():
        p = line.split()
        if p:
            out.setdefault(p[0], {"load": "loaded", "active": "inactive", "sub": "dead"})
            out[p[0]]["file_state"] = p[1] if len(p) > 1 else ""
    for name in list(out):
        rc, txt = _run(["systemctl", "show", name, "--no-pager", "-p", "FragmentPath", "-p", "DropInPaths", "-p", "ExecStart",
                        "-p", "TriggeredBy", "-p", "Triggers", "-p", "LoadState", "-p", "ActiveState", "-p", "UnitFileState",
                        "-p", "Description", "-p", "Unit"])
        info = {}
        for l in txt.splitlines():
            if "=" in l:
                k, v = l.split("=", 1)
                info[k] = v
        out[name].update(info)
    return out


def _exec_paths(execstart):
    paths = []
    m = re.search(r"argv\[\]=([^;]*)", execstart or "")
    if m:
        for tok in m.group(1).split():
            if tok.startswith("/") and not tok.startswith(("/dev/", "/proc/")) and "=" not in tok and "*" not in tok:
                paths.append(tok.rstrip(","))
    return paths


def _listening():
    ports = set()
    rc, txt = _run(["ss", "-ltnH"])
    for line in txt.splitlines():
        p = line.split()
        if len(p) >= 4:
            ports.add(p[3].rsplit(":", 1)[-1])
    return ports


def _fw_ports():
    """[(port, via)] single TCP ports opened in the host firewall."""
    out = []
    if shutil.which("firewall-cmd"):
        rc, txt = _run(["firewall-cmd", "--list-ports"])
        if rc == 0:
            for tok in txt.split():
                m = re.match(r"^(\d+)/tcp$", tok)
                if m:
                    out.append((m.group(1), "firewalld"))
            return out
    if shutil.which("ufw"):
        rc, txt = _run(["ufw", "status"])
        for line in txt.splitlines():
            m = re.match(r"^(\d+)/tcp\s+ALLOW", line.strip())
            if m and (m.group(1), "ufw") not in out:
                out.append((m.group(1), "ufw"))
    return out


def _cybercp_registered():
    txt = _read(CYBERCP + "/CyberCP/settings.py", 2 * 1024 * 1024) + "\n" + _read(CYBERCP + "/CyberCP/urls.py", 2 * 1024 * 1024)
    return txt


def _item(kind, path, title, reason, level, size=0, refs=None, extra=None):
    d = {"id": _fid(kind, path), "kind": kind, "path": path, "title": title, "reason": reason, "level": level,
         "size": size, "refs": (refs or [])[:6]}
    if extra:
        d.update(extra)
    return d


# ------------------------------------------------------------------ kalıntı taraması
def scan():
    corpus = Corpus()
    units = _units()
    found = []
    is_sudo = lambda p: p.startswith("/etc/sudoers.d/")
    is_backup = lambda p: bool(re.search(r"\.(bak|orig)|agfo-bak|\.old$|\.clobbered", p))

    # 1) systemd
    for name, u in sorted(units.items()):
        if SELF in name:
            continue
        frag = u.get("FragmentPath", "")
        if u.get("LoadState") == "not-found" or u.get("load") == "not-found":
            found.append(_item("unit", name, name, "Birim dosyası silinmiş ama sistemde hâlâ yüklü%s" %
                               (" ve çalışıyor" if u.get("ActiveState") == "active" else ""), "certain",
                               extra={"unit": name, "fragment": ""}))
            continue
        missing = [p for p in _exec_paths(u.get("ExecStart", "")) if not os.path.exists(p)]
        if missing:
            found.append(_item("unit", name, name, "Çalıştırdığı dosya yok: %s" % ", ".join(missing[:2]), "certain",
                               extra={"unit": name, "fragment": frag}))
            continue
        if name.endswith(".timer") or name.endswith(".path"):
            target = u.get("Unit") or u.get("Triggers", "").split(" ")[0]
            if target and units.get(target, {}).get("LoadState") == "not-found":
                found.append(_item("unit", name, name, "Tetiklediği %s yok" % target, "certain",
                                   extra={"unit": name, "fragment": frag}))
            continue
        if name.endswith(".service") and u.get("UnitFileState") == "disabled" and u.get("ActiveState") in ("inactive", "failed") \
                and not u.get("TriggeredBy"):
            refs = corpus.refs([name[:-8]], exclude=[frag, frag + ".d"], skip=lambda p: p.startswith(tuple(UNIT_DIRS)))
            found.append(_item("unit", name, name, "Kapalı, hiçbir şey başlatmıyor", "possible", refs=refs,
                               extra={"unit": name, "fragment": frag}))
        elif u.get("ActiveState") == "failed":
            found.append(_item("unit", name, name, "Hata durumunda (failed)", "info", extra={"unit": name, "fragment": frag}))

    # 2) sudoers
    for p in sorted(glob.glob("/etc/sudoers.d/*")):
        t = _read(p)
        if "agfo" not in (os.path.basename(p) + t):
            continue
        if is_backup(p) or "." in os.path.basename(p):
            found.append(_item("file", p, os.path.basename(p), "Yedek dosya (sudo bunu okumaz)", "certain", _size(p)))
            continue
        cmds = sorted(set(re.findall(r"(/usr/local/s?bin/agfo[A-Za-z0-9_.-]*)", t)))
        gone = [c for c in cmds if not os.path.exists(c)]
        if cmds and len(gone) == len(cmds):
            found.append(_item("file", p, os.path.basename(p), "İzin verdiği komut yok: %s" % ", ".join(gone[:2]), "certain", _size(p)))
            continue
        if "cyberpanel" in t:
            unused = []
            for c in cmds:
                users = corpus.refs([os.path.basename(c)], exclude=[c], skip=lambda x: is_sudo(x) or is_backup(x) or not x.startswith(CYBERCP), limit=1)
                if not [u for u in users if u.startswith(CYBERCP)]:
                    unused.append(c)
            if cmds and len(unused) == len(cmds):
                found.append(_item("file", p, os.path.basename(p), "CyberPanel'de bu izni kullanan ekran yok (%s)" %
                                   ", ".join(os.path.basename(c) for c in cmds[:2]), "possible", _size(p),
                                   extra={"group": [c for c in cmds if os.path.exists(c)]}))

    # 3) yardımcı komutlar
    flagged = {g for f in found for g in f.get("group", [])}
    for p in sorted(glob.glob("/usr/local/sbin/agfo*") + glob.glob("/usr/local/bin/agfo*")):
        b = os.path.basename(p)
        if is_backup(p):
            found.append(_item("file", p, b, "Eski yedek kopya", "certain", _size(p)))
            continue
        users = corpus.refs([b], exclude=[p], skip=lambda x: is_sudo(x) or is_backup(x), limit=1)
        if users:
            continue
        if p in flagged:
            found.append(_item("file", p, b, "Yalnız kullanılmayan sudo izni çağırıyor", "possible", _size(p)))
        else:
            hint = any(h in b for h in MANUAL_HINT)
            found.append(_item("file", p, b, "Hiçbir servis, zamanlayıcı ya da uygulama çağırmıyor%s" %
                               (" (elle kullanılan komut olabilir)" if hint else ""), "info" if hint else "possible", _size(p)))

    # 4) cron
    for p in sorted(glob.glob("/etc/cron.d/*")):
        t = _read(p)
        if "agfo" not in (os.path.basename(p) + t):
            continue
        if is_backup(p):
            found.append(_item("file", p, os.path.basename(p), "Yedek dosya", "certain", _size(p)))
            continue
        paths = [x for x in re.findall(r"(/(?:usr|opt|root|home|var|etc)/[A-Za-z0-9_./-]+)", t) if "agfo" in x]
        gone = [x for x in paths if not os.path.exists(x)]
        if paths and gone:
            found.append(_item("file", p, os.path.basename(p), "Çalıştırdığı dosya yok: %s" % gone[0], "certain", _size(p)))

    # 5) klasörler
    live_units = {n: u for n, u in units.items() if u.get("ActiveState") == "active"}
    for p in sorted(glob.glob("/opt/agfo*") + glob.glob("/etc/agfo*") + glob.glob("/var/lib/agfo*") + glob.glob("/var/lib/agfo/*")):
        if p in FRAMEWORK or os.path.islink(p) or SELF in p or is_backup(p):
            continue
        b = os.path.basename(p)
        stem = re.sub(r"\.(json|env|secret|conf)$", "", b)
        users = corpus.refs([p, '"%s"' % b, "'%s'" % b, '"%s"' % stem, "'%s'" % stem, "/%s/" % stem, "/%s\"" % stem, "/%s'" % stem],
                            exclude=[p], skip=is_backup, limit=1)
        if any(p in (u.get("ExecStart", "") + u.get("FragmentPath", "")) for u in live_units.values()):
            continue
        if not users:
            found.append(_item("path", p, p, "Hiçbir servis, komut ya da uygulama bu yolu kullanmıyor", "possible", _size(p)))

    # 6) CyberPanel modülleri
    reg = _cybercp_registered()
    for p in sorted(glob.glob(CYBERCP + "/agfo*")):
        b = os.path.basename(p)
        if not os.path.isdir(p):
            continue
        if not re.search(_name_rx(b), reg):
            found.append(_item("path", p, b, "CyberPanel'e kayıtlı değil (ayarlarda ve adreslerde yok)", "possible", _size(p)))
    for b in sorted(set(re.findall(r"[\"'](agfo[A-Z][A-Za-z]+)[\"']", reg)) | set(re.findall(r"include\([\"'](agfo[A-Za-z]+)\.urls", reg))):
        if not os.path.isdir(os.path.join(CYBERCP, b)):
            found.append(_item("info", "cybercp:" + b, b, "CyberPanel ayarlarında kayıtlı ama klasörü yok", "info"))

    # 7) menü ve kurulum kayıtları
    for p in sorted(glob.glob("/var/lib/agfo/menu.d/*.json")):
        try:
            m = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            m = {}
        src = m.get("url_from", "")
        if src and not os.path.exists(src):
            found.append(_item("file", p, os.path.basename(p), "Menü girdisinin aracı yok (%s)" % src, "certain", _size(p)))
    for p in sorted(glob.glob("/var/lib/agfo/installed/*.json")):
        try:
            m = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        paths = [x for x in (m.get("paths") or []) if isinstance(x, str)]
        if paths and not any(os.path.exists(x) for x in paths):
            found.append(_item("file", p, os.path.basename(p), "Kurulum kaydının dosyalarının hiçbiri yok", "certain", _size(p)))

    # 8) güvenlik duvarı
    listening = _listening()
    for port, via in _fw_ports():
        if port not in listening and port not in STD_PORTS:
            found.append(_item("port", "%s/tcp" % port, "%s/tcp" % port, "Güvenlik duvarında açık, dinleyen servis yok (%s)" % via,
                               "certain" if 8800 <= int(port) <= 8899 or 18000 <= int(port) <= 18999 else "possible",
                               extra={"port": port, "via": via}))

    # 9) LiteSpeed gömme blokları
    for p in glob.glob("/usr/local/lsws/conf/vhosts/*/vhost.conf"):
        t = _read(p)
        for m in re.finditer(r"# agfo-embed:start(.*?)# agfo-embed:end", t, re.S):
            pm = re.search(r"address\s+https?://[^:\s]+:(\d+)", m.group(1))
            if pm and pm.group(1) not in listening:
                found.append(_item("info", p + "#" + pm.group(1), os.path.basename(os.path.dirname(p)),
                                   "Gömme bloğu %s portuna gidiyor ama orada servis yok" % pm.group(1), "info"))

    # 10) WordPress kalıntıları
    cut = time.time() - 86400
    for wc in glob.glob("/home/*/public_html/wp-content"):
        for d in glob.glob(wc + "/.agfo-*"):
            try:
                if os.lstat(d).st_mtime < cut:
                    found.append(_item("path", d, d.replace("/home/", "").replace("/public_html/wp-content", ""),
                                       "Yarım kalmış dağıtım/şablon klasörü", "certain", _size(d)))
            except OSError:
                pass
        loader = wc + "/mu-plugins/agfo-mesh-failsafe-loader.php"
        if os.path.isfile(loader) and not os.path.isdir(wc + "/plugins/agfo-update-mesh"):
            found.append(_item("file", loader, loader.split("/")[2] + " · Mesh yükleyici", "Yüklediği Mesh eklentisi sitede yok", "certain", _size(loader)))
    for d in glob.glob("/home/*/public_html.agfo-old-*") + glob.glob("/home/*/public_html.old*"):
        found.append(_item("path", d, d.replace("/home/", ""), "Eski site kopyası", "possible", _size(d)))

    # WordPress kodunda anılanlar ve son günlerde değişmiş klasörler kalıntı sayılmaz
    cand = [f for f in found if f["level"] == "possible" and f["kind"] in ("path", "file") and not f["path"].startswith("/home/")]
    needles = {}
    for f in cand:
        needles[f["path"]] = f
        b = os.path.basename(f["path"])
        if len(b) > 8 and b.startswith("agfo"):
            needles[b] = f
    if needles and glob.glob("/home/*/public_html/wp-content"):
        argv = ["grep", "-rhoIsF", "--include=*.php"]
        for n in needles:
            argv += ["-e", n]
        rc, out = _run(argv + glob.glob("/home/*/public_html/wp-content"), 60)
        hit = set(out.splitlines()) if rc in (0, 1) else set()
        for n in hit:
            f = needles.get(n.strip())
            if f and f in found:
                found.remove(f)
    week = time.time() - 3 * 86400
    for f in found:
        if f["level"] == "possible" and f["kind"] == "path" and os.path.isdir(f["path"]) and _newest(f["path"]) > week:
            f["level"], f["reason"] = "info", f["reason"] + " · son 3 günde değişmiş, kullanımda olabilir"

    order = {"certain": 0, "possible": 1, "info": 2}
    found.sort(key=lambda f: (order.get(f["level"], 3), f["kind"], f["path"]))
    return {"items": found, "scanned": int(time.time()), "host": socket.gethostname()}


# ------------------------------------------------------------------ arşive taşıma ve geri alma
def _batch(label):
    d = os.path.join(RETIRED, "clean-%s-%s" % (_now(), re.sub(r"[^a-z0-9-]", "", label.lower())[:40] or "x"))
    os.makedirs(os.path.join(d, "files"), mode=0o700, exist_ok=False)
    return d


def _move(src, batch, rec):
    dst = os.path.join(batch, "files", src.lstrip("/"))
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    shutil.move(src, dst)
    rec.append({"op": "move", "src": src, "dst": dst})


def _unit_retire(name, frag, batch, rec):
    st = _units_state(name)
    _run(["systemctl", "stop", name], 120)
    _run(["systemctl", "disable", name], 60)
    rec.append({"op": "unit", "name": name, "was_active": st.get("ActiveState") == "active",
                "was_enabled": st.get("UnitFileState") == "enabled"})
    for p in ([frag] if frag else []) + [os.path.join(d, name) for d in UNIT_DIRS] + [os.path.join(d, name + ".d") for d in ("/etc/systemd/system",)]:
        if p and os.path.lexists(p) and p.startswith("/etc/systemd/system/"):
            _move(p, batch, rec)
    _run(["systemctl", "daemon-reload"])
    _run(["systemctl", "reset-failed", name])


def _units_state(name):
    rc, txt = _run(["systemctl", "show", name, "-p", "ActiveState", "-p", "UnitFileState"])
    return dict(l.split("=", 1) for l in txt.splitlines() if "=" in l)


def _port_close(port, via, rec):
    if via == "firewalld":
        _run(["firewall-cmd", "--permanent", "--remove-port=%s/tcp" % port])
        _run(["firewall-cmd", "--reload"])
    elif via == "ufw":
        _run(["ufw", "delete", "allow", "%s/tcp" % port])
    rec.append({"op": "port", "port": port, "via": via})


def _do(item, batch, rec):
    k, p = item["kind"], item["path"]
    if k == "unit":
        _unit_retire(item.get("unit") or p, item.get("fragment", ""), batch, rec)
    elif k == "port":
        _port_close(item["port"], item["via"], rec)
    elif k in ("file", "path"):
        if os.path.lexists(p):
            _move(p, batch, rec)
    else:
        raise CleanError("Bu kayıt yalnız bilgi içindir: %s" % item["title"])


def _finish(batch, rec, title, kind):
    after = []
    if any(r["src"].startswith("/var/lib/agfo/menu.d/") for r in rec if r["op"] == "move") and shutil.which("agfo-menu"):
        _run(["agfo-menu", "sync"], 120)
        after.append("menü eşitlendi")
    if any(r["op"] == "edit" for r in rec):
        _run(["systemctl", "restart", "--no-block", "lscpd"])
        after.append("CyberPanel yeniden başlatıldı")
    meta = {"title": title, "kind": kind, "time": int(time.time()), "host": socket.gethostname(), "steps": rec}
    with open(os.path.join(batch, "restore.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=1, ensure_ascii=False)
    return after


def retire(ids, confirm):
    if confirm != "KALDIR":
        raise CleanError("Onay için KALDIR yazın")
    ids = set(ids or [])
    if not ids:
        raise CleanError("Öğe seçin")
    items = [i for i in scan()["items"] if i["id"] in ids]
    if not items:
        raise CleanError("Seçilen öğeler artık listede yok, yeniden tarayın")
    batch = _batch("kalinti")
    rec, done, errors = [], [], []
    # birimler önce, sonra dosyalar (servis durmadan dosyası taşınmasın)
    for it in sorted(items, key=lambda x: {"unit": 0, "port": 1}.get(x["kind"], 2)):
        try:
            _do(it, batch, rec)
            done.append(it["title"])
        except Exception as exc:
            errors.append("%s: %s" % (it["title"], exc))
    after = _finish(batch, rec, "%d kalıntı" % len(done), "orphans")
    _audit("clean_retire", {"batch": os.path.basename(batch), "items": done, "errors": errors})
    return {"batch": os.path.basename(batch), "done": done, "errors": errors, "after": after}


def archive():
    out = []
    if not os.path.isdir(RETIRED):
        return out
    for e in sorted(os.scandir(RETIRED), key=lambda x: x.stat(follow_symlinks=False).st_mtime, reverse=True):
        meta = {}
        rp = os.path.join(e.path, "restore.json") if e.is_dir(follow_symlinks=False) else ""
        if rp and os.path.isfile(rp):
            try:
                meta = json.load(open(rp, encoding="utf-8"))
            except (OSError, ValueError):
                meta = {}
        st = e.stat(follow_symlinks=False)
        out.append({"name": e.name, "title": meta.get("title") or e.name, "kind": meta.get("kind") or "",
                    "time": int(meta.get("time") or st.st_mtime), "size": _size(e.path),
                    "restorable": bool(meta) and not meta.get("restored"), "restored": meta.get("restored"),
                    "steps": len(meta.get("steps") or [])})
    return out


def _entry(name):
    if not re.match(r"^[A-Za-z0-9._@+-]{1,200}$", name or "") or name in (".", ".."):
        raise CleanError("Geçersiz arşiv kaydı")
    p = os.path.join(RETIRED, name)
    if not os.path.lexists(p):
        raise CleanError("Arşiv kaydı yok")
    return p


def restore(name):
    p = _entry(name)
    rp = os.path.join(p, "restore.json")
    try:
        meta = json.load(open(rp, encoding="utf-8"))
    except (OSError, ValueError):
        raise CleanError("Bu kayıt geri alınamaz (geri alma bilgisi yok)")
    if meta.get("restored"):
        raise CleanError("Bu kayıt zaten geri alındı")
    done, errors = [], []
    for s in reversed(meta.get("steps") or []):
        try:
            if s["op"] == "move":
                if os.path.lexists(s["src"]):
                    raise CleanError("yerinde başka dosya var")
                os.makedirs(os.path.dirname(s["src"]), exist_ok=True)
                shutil.move(s["dst"], s["src"])
                done.append(s["src"])
            elif s["op"] == "port":
                if s["via"] == "firewalld":
                    _run(["firewall-cmd", "--permanent", "--add-port=%s/tcp" % s["port"]])
                    _run(["firewall-cmd", "--reload"])
                elif s["via"] == "ufw":
                    _run(["ufw", "allow", "%s/tcp" % s["port"]])
                done.append("%s/tcp" % s["port"])
            elif s["op"] == "unit":
                _run(["systemctl", "daemon-reload"])
                if s.get("was_enabled"):
                    _run(["systemctl", "enable", s["name"]])
                if s.get("was_active"):
                    _run(["systemctl", "start", s["name"]], 120)
                done.append(s["name"])
            elif s["op"] == "edit":
                shutil.copy2(s["backup"], s["src"])
                done.append(s["src"])
        except Exception as exc:
            errors.append("%s: %s" % (s.get("src") or s.get("name") or s.get("port"), exc))
    if any(s["op"] == "edit" for s in meta.get("steps") or []):
        _run(["systemctl", "restart", "--no-block", "lscpd"])
    if any(s["op"] == "move" and s["src"].startswith("/var/lib/agfo/menu.d/") for s in meta.get("steps") or []) and shutil.which("agfo-menu"):
        _run(["agfo-menu", "sync"], 120)
    meta["restored"] = int(time.time())
    with open(rp, "w", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=1, ensure_ascii=False)
    _audit("clean_restore", {"batch": name, "done": len(done), "errors": errors})
    return {"done": done, "errors": errors}


def purge(names, confirm):
    if confirm != "SİL":
        raise CleanError("Kalıcı silme için SİL yazın")
    freed, done = 0, []
    for n in names or []:
        p = _entry(n)
        s = _size(p)
        if os.path.isdir(p) and not os.path.islink(p):
            shutil.rmtree(p)
        else:
            os.remove(p)
        freed += s
        done.append(n)
    _audit("clean_purge", {"entries": done, "freed": freed})
    return {"done": done, "freed": freed}


# ------------------------------------------------------------------ uygulama kaldırıcı
PROTECTED = {SELF}
MODULE_SLUG = {"agfoSafeGuardServer": "agfo-safeguard", "agfoTrustedAdmins": "agfo-safeguard-trusted-admins",
               "agfoWPBackup": "agfo-wp-backup", "agfoPackageRunner": "agfo-package-runner", "agfoNASLink": "agfo-nas-link",
               "agfoEgitimStudyosuProxy": "agfo-egitim-studyosu", "agfoBackupRestore": "agfo-backup-restore"}
CORE = {"agfo-dns": "Domain Center bu servisle çalışır", "agfo-domains": "Domain Center alan adı listesi",
        "agfo-ssh-terminal": "Tarayıcı terminali", "agfo-firewall-ai": "Güvenlik paneli",
        "agfo-safeguard": "Güvenlik motoru", "agfo-package-runner": "Paket çalıştırıcı"}


def _slug_of(name):
    n = re.sub(r"\.(service|timer|path|socket)$", "", name)
    n = re.sub(r"-(certwatch|backend|php|cron|proxy|watch|console|firewall)$", "", n)
    return n


def _camel(slug):
    parts = slug.split("-")
    return parts[0] + "".join(x[:1].upper() + x[1:] for x in parts[1:])


def apps():
    """AGFO components grouped by app slug, with every trace found on the server."""
    units = _units()
    groups = {}

    def g(slug):
        return groups.setdefault(slug, {"slug": slug, "units": [], "paths": [], "running": False, "ports": []})
    for name, u in units.items():
        s = _slug_of(name)
        if s.startswith("agfo"):
            g(s)["units"].append(name)
            if u.get("ActiveState") == "active" and name.endswith(".service"):
                g(s)["running"] = True
    for p in glob.glob("/opt/agfo*"):
        g(os.path.basename(p))
    for p in glob.glob(CYBERCP + "/agfo*"):
        b = os.path.basename(p)
        slug = MODULE_SLUG.get(b) or "agfo-" + "-".join(w.lower() for w in re.findall(r"[A-Z]+(?=[A-Z][a-z]|$)|[A-Z]?[a-z0-9]+", b[4:]))
        g(slug)["cybercp"] = b
    # bir uygulamanın yan servisleri (agfo-x-panel, agfo-x-dns...) /opt/agfo-x sahibine katılır
    owners = sorted([k for k in groups if os.path.isdir("/opt/" + k)], key=len, reverse=True)
    for slug in list(groups):
        parent = next((o for o in owners if slug != o and slug.startswith(o + "-") and not os.path.isdir("/opt/" + slug)), None)
        if parent:
            child = groups.pop(slug)
            groups[parent]["units"] += child["units"]
            groups[parent]["running"] = groups[parent]["running"] or child["running"]
            if child.get("cybercp") and not groups[parent].get("cybercp"):
                groups[parent]["cybercp"] = child["cybercp"]
    for slug, a in groups.items():
        a["paths"] = traces(slug, units, a.get("cybercp"))
        a["size"] = sum(_size(p) for p in a["paths"] if os.path.exists(p))
        cfg = "/opt/%s/config/config.json" % slug
        try:
            port = json.load(open(cfg, encoding="utf-8")).get("port")
            if port:
                a["ports"].append(str(port))
        except (OSError, ValueError):
            pass
        try:
            a["version"] = open("/opt/%s/VERSION" % slug).read().strip()[:20]
        except OSError:
            a["version"] = ""
        a["protected"] = slug in PROTECTED
        a["warn"] = next((v for k, v in CORE.items() if slug == k or slug.startswith(k + "-")), "")
    return sorted([a for a in groups.values() if a["paths"] or a["units"]], key=lambda a: a["slug"])


def traces(slug, units=None, cybercp=None):
    units = units if units is not None else _units()
    out = []
    pats = ["/opt/%s" % slug, "/etc/%s" % slug, "/etc/%s.*" % slug, "/etc/%s-*" % slug, "/var/lib/%s" % slug,
            "/var/lib/%s.*" % slug, "/var/lib/agfo/%s" % slug, "/var/lib/agfo/%s-*" % slug, "/var/log/%s" % slug,
            "/var/log/%s*" % slug, "/usr/local/sbin/%s" % slug, "/usr/local/sbin/%s-*" % slug, "/usr/local/sbin/%sctl" % slug,
            "/usr/local/bin/%s" % slug, "/usr/local/bin/%s-*" % slug, "/etc/sudoers.d/%s" % slug, "/etc/sudoers.d/*-%s" % slug,
            "/etc/cron.d/%s" % slug, "/etc/cron.d/%s-*" % slug, "/var/lib/agfo/menu.d/%s.json" % slug,
            "/var/lib/agfo/installed/%s.json" % slug, "/var/lib/agfo/packages/%s" % slug, "/etc/logrotate.d/%s" % slug]
    for pat in pats:
        for p in glob.glob(pat):
            if p not in out:
                out.append(p)
    # kurulum kaydındaki yollar
    try:
        m = json.load(open("/var/lib/agfo/installed/%s.json" % slug, encoding="utf-8"))
        for p in (m.get("paths") or []) + (m.get("files_added") or []):
            if isinstance(p, str) and p.startswith("/") and os.path.lexists(p) and p not in out and "agfo" in p \
                    and not p.startswith(CYBERCP + "/") and not p.startswith(("/etc/systemd/", "/lib/systemd/")):
                out.append(p)
    except (OSError, ValueError):
        pass
    if cybercp and os.path.isdir(os.path.join(CYBERCP, cybercp)):
        out.append(os.path.join(CYBERCP, cybercp))
    # aynı slugı adında taşımayan ama bu uygulamanın komutuna izin veren sudoers dosyaları
    helpers = [os.path.basename(p) for p in out if p.startswith("/usr/local/")]
    for p in glob.glob("/etc/sudoers.d/*"):
        if p not in out and helpers and any(re.search(_name_rx(h), _read(p)) for h in helpers):
            out.append(p)
    return out


def _cybercp_unregister(module, batch, rec):
    """Remove a module's lines from CyberPanel settings.py/urls.py (copies kept); verify with manage.py check."""
    edited = []
    for f in (CYBERCP + "/CyberCP/settings.py", CYBERCP + "/CyberCP/urls.py"):
        txt = _read(f, 4 * 1024 * 1024)
        if not txt or not re.search(_name_rx(module), txt):
            continue
        backup = os.path.join(batch, "edits", os.path.basename(f))
        os.makedirs(os.path.dirname(backup), exist_ok=True)
        shutil.copy2(f, backup)
        lines = txt.split("\n")
        keep = []
        for line in lines:
            if re.search(_name_rx(module), line) and (line.strip().startswith(("INSTALLED_APPS", "urlpatterns", "path(", "re_path(")) or
                                                       re.match(r"^\s*[\"']%s[\"'],?\s*$" % re.escape(module), line)):
                continue
            keep.append(line)
        with open(f, "w", encoding="utf-8") as fh:
            fh.write("\n".join(keep))
        rec.append({"op": "edit", "src": f, "backup": backup})
        edited.append(f)
    if edited:
        py = CYBERCP + "/bin/python" if os.path.isfile(CYBERCP + "/bin/python") else "python3"
        rc, out = _run([py, CYBERCP + "/manage.py", "check"], 180)
        if rc != 0:
            for s in rec:
                if s["op"] == "edit":
                    shutil.copy2(s["backup"], s["src"])
            raise CleanError("CyberPanel ayar denetimi geçmedi, değişiklik geri alındı: %s" % out[-300:])
    return edited


def remove_app(slug, confirm):
    if not re.match(r"^agfo[a-z0-9-]{1,60}$", slug or ""):
        raise CleanError("Geçersiz uygulama")
    if slug in PROTECTED:
        raise CleanError("App Store kendini kaldıramaz")
    if confirm != slug:
        raise CleanError("Onay için uygulama adını aynen yazın: %s" % slug)
    app = next((a for a in apps() if a["slug"] == slug), None)
    if not app:
        raise CleanError("Uygulama bulunamadı")
    batch = _batch(slug)
    rec, done, errors = [], [], []
    for u in sorted(app["units"], key=lambda n: (not n.endswith((".timer", ".path")), n)):
        try:
            _unit_retire(u, "", batch, rec)
            done.append(u)
        except Exception as exc:
            errors.append("%s: %s" % (u, exc))
    if app.get("cybercp"):
        try:
            _cybercp_unregister(app["cybercp"], batch, rec)
            done.append("CyberPanel kaydı: %s" % app["cybercp"])
        except Exception as exc:
            errors.append(str(exc))
    if not errors or not app.get("cybercp"):
        for p in app["paths"]:
            try:
                if os.path.lexists(p):
                    _move(p, batch, rec)
                    done.append(p)
            except Exception as exc:
                errors.append("%s: %s" % (p, exc))
        fw = dict(_fw_ports())
        listening = _listening()
        for port in app["ports"]:
            if port in fw and port not in listening:
                _port_close(port, fw[port], rec)
                done.append("%s/tcp kapatıldı" % port)
    after = _finish(batch, rec, slug, "app")
    _audit("clean_remove_app", {"app": slug, "batch": os.path.basename(batch), "done": len(done), "errors": errors})
    return {"batch": os.path.basename(batch), "done": done, "errors": errors, "after": after}


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "auto":
        auto()
    elif len(sys.argv) > 1 and sys.argv[1] == "scan":
        print(json.dumps(scan(), ensure_ascii=False, indent=1))
    elif len(sys.argv) > 1 and sys.argv[1] == "apps":
        print(json.dumps(apps(), ensure_ascii=False, indent=1))
