"""Package Runner bridge for Domain Center.

Uses the same inbox, queue helper, logs and results as the CyberPanel Package Runner
(/package-runner/), so a job started here shows up there and the other way round.
Python 3.8 compatible; standard library only.
"""
import hashlib
import json
import os
import re
import subprocess
import time
import uuid
import zipfile

BASE = "/var/lib/agfo-package-runner"
INBOX = os.path.join(BASE, "inbox")
LOGS = os.path.join(BASE, "logs")
RESULTS = os.path.join(BASE, "results")
HELPER = "/usr/local/sbin/agfo-package-runner-exec"
MAX_SIZE = 25 * 1024 * 1024
JOB_RE = re.compile(r"^[a-f0-9]{32}$")
NAME_RE = re.compile(r"[^A-Za-z0-9._ ()+-]")
ENTRY = ("install.sh", "upgrade.sh", "run.sh")
PATTERNS = {
    "rm -rf": "Toplu silme (rm -rf)",
    "apt-get": "APT paket işlemi",
    "systemctl": "Servis değişikliği",
    "docker": "Docker işlemi",
    "sudo": "Yetki komutu",
    "/etc/": "Sistem yapılandırması",
    "/usr/local/": "Sistem kurulum yolu",
}


class RunnerError(Exception):
    pass


def available():
    return os.path.isfile(HELPER) and os.path.isdir(INBOX)


def _need():
    if not available():
        raise RunnerError("Package Runner bu sunucuda kurulu değil")


def _job_dir(job):
    if not JOB_RE.match(job or ""):
        raise RunnerError("Geçersiz iş")
    d = os.path.join(INBOX, job)
    if os.path.islink(d) or not os.path.isdir(d):
        raise RunnerError("İş bulunamadı")
    return d


def _meta(job):
    try:
        with open(os.path.join(INBOX, job, "metadata.json"), encoding="utf-8") as fh:
            m = json.load(fh)
        return m if isinstance(m, dict) else None
    except (OSError, ValueError):
        return None


def _status(job):
    exitfile = os.path.join(RESULTS, job + ".exit")
    if os.path.isfile(exitfile):
        try:
            code = open(exitfile, encoding="utf-8").read().strip()
        except OSError:
            code = "?"
        return ("done" if code == "0" else "failed"), code
    if os.path.isfile(os.path.join(LOGS, job + ".log")):
        return "running", None
    if os.path.isfile(os.path.join(RESULTS, job + ".lock")):
        return "queued", None
    return "ready", None


def _package(job):
    d = _job_dir(job)
    for name in ("package.zip", "package.sh"):
        p = os.path.join(d, name)
        if os.path.isfile(p) and not os.path.islink(p):
            return p
    raise RunnerError("Paket dosyası yok")


def jobs(limit=40):
    _need()
    rows = []
    try:
        dirs = [e for e in os.scandir(INBOX) if JOB_RE.match(e.name) and e.is_dir(follow_symlinks=False)]
    except OSError:
        dirs = []
    dirs.sort(key=lambda e: e.stat().st_mtime, reverse=True)
    for e in dirs[:limit]:
        m = _meta(e.name)
        if not m:
            continue
        st, code = _status(e.name)
        rows.append({"id": e.name, "name": str(m.get("name", ""))[:160], "size": int(m.get("size") or 0),
                     "type": m.get("type", ""), "status": st, "exit": code, "created": int(e.stat().st_mtime),
                     "source": m.get("source", "")})
    return rows


def preview(path):
    text, entry, files = "", "", []
    try:
        if path.endswith(".sh"):
            text = open(path, encoding="utf-8", errors="replace").read(16000)
            entry = "package.sh"
        else:
            with zipfile.ZipFile(path) as z:
                files = z.namelist()
                entry = next((n for n in ENTRY if n in files), "")
                if entry:
                    text = z.read(entry).decode("utf-8", "replace")[:12000]
    except Exception as exc:
        text = "Önizleme hatası: %s" % exc
    low = (text + "\n" + "\n".join(files)).lower()
    warnings = [t for k, t in PATTERNS.items() if k in low]
    return {"entry": entry, "files": files[:200], "file_count": len(files), "script": text, "warnings": warnings}


def job(job_id, offset=0):
    _need()
    path = _package(job_id)
    m = _meta(job_id) or {}
    st, code = _status(job_id)
    log, total = "", 0
    logfile = os.path.join(LOGS, job_id + ".log")
    if os.path.isfile(logfile):
        try:
            with open(logfile, "rb") as fh:
                fh.seek(0, 2)
                total = fh.tell()
                start = min(max(int(offset or 0), 0), total)
                if total - start > 60000:
                    start = total - 60000
                fh.seek(start)
                log = fh.read().decode("utf-8", "replace")
        except OSError:
            pass
    return {"id": job_id, "name": m.get("name", ""), "sha256": m.get("sha256", ""), "size": m.get("size", 0),
            "status": st, "exit": code, "preview": preview(path), "log": log, "log_total": total}


def upload(name, data):
    _need()
    name = NAME_RE.sub("_", os.path.basename(str(name or "")))[:120] or "package.zip"
    suffix = os.path.splitext(name)[1].lower()
    if suffix not in (".zip", ".sh"):
        raise RunnerError("Yalnız .zip ve .sh paketleri")
    if not data:
        raise RunnerError("Paket boş")
    if len(data) > MAX_SIZE:
        raise RunnerError("Paket 25 MB sınırını aşıyor")
    if suffix == ".zip":
        import io
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as z:
                names = set(z.namelist())
        except zipfile.BadZipFile:
            raise RunnerError("ZIP okunamadı")
        if not any(n in names for n in ENTRY):
            raise RunnerError("ZIP kökünde install.sh, upgrade.sh ya da run.sh yok")
    st = os.stat(INBOX)
    job_id = uuid.uuid4().hex
    d = os.path.join(INBOX, job_id)
    os.mkdir(d, 0o750)
    target = os.path.join(d, "package" + suffix)
    with open(target, "xb") as fh:
        fh.write(data)
    meta = {"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data), "type": suffix,
            "source": "domain-center", "uploaded": int(time.time())}
    with open(os.path.join(d, "metadata.json"), "x", encoding="utf-8") as fh:
        json.dump(meta, fh, indent=2)
    for p in (d, target, os.path.join(d, "metadata.json")):
        os.chown(p, st.st_uid, st.st_gid)   # CyberPanel Package Runner reads the inbox as its own user
    os.chmod(target, 0o640)
    os.chmod(os.path.join(d, "metadata.json"), 0o640)
    return {"id": job_id, "name": name, "sha256": meta["sha256"], "size": len(data)}


def run(job_id, confirm):
    _need()
    if confirm != "YES":
        raise RunnerError("Açık onay gerekli")
    _package(job_id)
    m = _meta(job_id)
    if not m or not re.match(r"^[a-f0-9]{64}$", str(m.get("sha256", ""))):
        raise RunnerError("Paket bilgisi okunamadı")
    st, _ = _status(job_id)
    if st != "ready":
        raise RunnerError("Bu paket zaten çalıştırıldı")
    r = subprocess.run([HELPER, "queue", job_id, m["sha256"]], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       universal_newlines=True, timeout=30)
    if r.returncode != 0:
        raise RunnerError(((r.stderr or r.stdout or "").strip() or "kuyruğa alınamadı")[-300:])
    return {"id": job_id, "status": "queued"}
