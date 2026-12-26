# -*- coding: utf-8 -*-
"""AGFO File Manager - JSON dosya servisi (/api/files/*), yeni arayuz icin.

Dosya islemleri dogrudan Python ile yapilir; hicbir yerde kabuk komutu calismaz.
Yeni dosyalar icinde bulunduklari klasorun sahibini alir, kaydetme sahibi ve izinleri korur.
Silinenler cop kutusuna tasinir. Yalnizca Python 3.8+ standart kutuphanesi.
"""
from __future__ import annotations

import grp
import json
import mimetypes
import os
import pwd
import secrets
import shutil
import stat
import tarfile
import threading
import time
import zipfile

TRASH = os.environ.get("AGFO_FM_TRASH", "/var/lib/agfo/file-manager/cop")
EDIT_MAX = 5 * 1024 * 1024
CHUNK = 256 * 1024
FIXED = {"/", "/bin", "/boot", "/dev", "/etc", "/home", "/lib", "/lib32", "/lib64", "/libx32", "/opt", "/proc", "/root", "/run",
         "/sbin", "/srv", "/sys", "/tmp", "/usr", "/usr/bin", "/usr/lib", "/usr/local", "/usr/local/lsws", "/usr/sbin", "/var",
         "/var/lib", "/var/lib/mysql", "/var/log"}
_NAMES = {}
_LOCK = threading.Lock()


class ApiError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


def clean(path):
    path = str(path or "")
    if not path.startswith("/") or "\0" in path or len(path) > 4000:
        raise ApiError("Geçersiz yol")
    return os.path.normpath("/" + path.lstrip("/"))


def name_ok(name):
    name = str(name or "").strip()
    if not name or name in (".", "..") or "/" in name or "\0" in name or len(name.encode("utf-8", "surrogateescape")) > 255:
        raise ApiError("Geçersiz ad")
    return name


def _who(kind, num):
    key = (kind, num)
    if key not in _NAMES:
        try:
            _NAMES[key] = (pwd.getpwuid(num).pw_name if kind == "u" else grp.getgrgid(num).gr_name)
        except KeyError:
            _NAMES[key] = str(num)
    return _NAMES[key]


def _text(s):
    return s.encode("utf-8", "surrogateescape").decode("utf-8", "replace")


def entry(path, name):
    full = os.path.join(path, name)
    st = os.lstat(full)
    link = stat.S_ISLNK(st.st_mode)
    out = {"n": _text(name), "m": int(st.st_mtime), "p": "%04o" % stat.S_IMODE(st.st_mode), "o": _who("u", st.st_uid), "g": _who("g", st.st_gid)}
    if link:
        try:
            out["l"] = _text(os.readlink(full))
            st = os.stat(full)
        except OSError:
            out["x"] = 1  # hedefi yok
    out["t"] = "d" if stat.S_ISDIR(st.st_mode) else "f" if stat.S_ISREG(st.st_mode) else "o"
    out["s"] = 0 if out["t"] == "d" else st.st_size
    return out


def listing(path):
    path = clean(path)
    if not os.path.isdir(path):
        raise ApiError("Klasör bulunamadı", 404)
    out = []
    for name in os.listdir(path):
        try:
            out.append(entry(path, name))
        except OSError:
            continue
    use = shutil.disk_usage(path)
    return {"path": path, "entries": out, "free": use.free, "total": use.total}


def read(path):
    path = clean(path)
    if not os.path.isfile(path):
        raise ApiError("Dosya bulunamadı", 404)
    st = os.stat(path)
    if st.st_size > EDIT_MAX:
        raise ApiError("Dosya düzenlemek için çok büyük (en fazla 5 MB)")
    with open(path, "rb") as fh:
        raw = fh.read(EDIT_MAX + 1)
    if b"\0" in raw:
        raise ApiError("Bu bir metin dosyası değil")
    for enc in ("utf-8", "cp1254", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    return {"path": path, "content": text, "enc": enc, "mtime": str(st.st_mtime_ns), "writable": True}


def _own(path, st):
    try:
        os.chown(path, st.st_uid, st.st_gid, follow_symlinks=False)
    except OSError:
        pass


def _new(path, mode=0o644):
    """Bos dosya: varsa hata; sahibi klasorunki."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode)
    os.fchmod(fd, mode)
    _own(path, os.stat(os.path.dirname(path)))
    return fd


def save(path, content, mtime=None, enc="utf-8", force=False):
    path = os.path.realpath(clean(path))
    if enc not in ("utf-8", "cp1254", "latin-1"):
        enc = "utf-8"
    try:
        data = str(content).encode(enc)
    except UnicodeEncodeError:
        data = str(content).encode("utf-8")
    if not os.path.isfile(path):
        raise ApiError("Dosya bulunamadı", 404)
    st = os.stat(path)
    if mtime and not force and int(mtime) != st.st_mtime_ns:
        raise ApiError("Dosya siz açtıktan sonra değişmiş", 409)
    tmp = os.path.join(os.path.dirname(path), ".agfo-%s.tmp" % secrets.token_hex(8))
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
            os.fchown(fh.fileno(), st.st_uid, st.st_gid)
            os.fchmod(fh.fileno(), stat.S_IMODE(st.st_mode))
        os.replace(tmp, path)
    except BaseException:
        if os.path.exists(tmp):
            os.unlink(tmp)
        raise
    return {"path": path, "mtime": str(os.stat(path).st_mtime_ns), "size": len(data)}


def _free(folder, name):
    """Ayni ad varsa 'ad (2).uzanti'."""
    if not os.path.lexists(os.path.join(folder, name)):
        return name
    base, ext = os.path.splitext(name)
    if base.endswith(".tar"):
        base, ext = base[:-4], ".tar" + ext
    for i in range(2, 1000):
        cand = "%s (%d)%s" % (base, i, ext)
        if not os.path.lexists(os.path.join(folder, cand)):
            return cand
    raise ApiError("Bu ad dolu")


def _guard(path):
    if path in FIXED or path == TRASH or TRASH.startswith(path + "/"):
        raise ApiError("%s sistem klasörü; taşınamaz ve silinemez" % path, 403)


def _items(folder, names):
    folder = clean(folder)
    if not isinstance(names, list) or not names or len(names) > 5000:
        raise ApiError("Öğe seçilmedi")
    out = []
    for n in names:
        p = os.path.join(folder, name_ok(n))
        if not os.path.lexists(p):
            raise ApiError("Bulunamadı: %s" % n, 404)
        out.append(p)
    return folder, out


def _copy(src, dst):
    if os.path.islink(src):
        os.symlink(os.readlink(src), dst)
    elif os.path.isdir(src):
        os.mkdir(dst, 0o755)
        for n in os.listdir(src):
            _copy(os.path.join(src, n), os.path.join(dst, n))
        shutil.copystat(src, dst)
    elif os.path.isfile(src):
        shutil.copy2(src, dst, follow_symlinks=False)
    else:
        return
    _own(dst, os.lstat(src))


def transfer(folder, names, dest, move):
    folder, items = _items(folder, names)
    dest = clean(dest)
    if not os.path.isdir(dest):
        raise ApiError("Hedef klasör bulunamadı", 404)
    real = os.path.realpath(dest)
    done = []
    for src in items:
        if os.path.isdir(src) and not os.path.islink(src) and (real + "/").startswith(os.path.realpath(src) + "/"):
            raise ApiError("Bir klasör kendi içine taşınamaz")
        if move:
            _guard(src)
            if os.path.dirname(src) == dest:
                continue
    for src in items:
        if move and os.path.dirname(src) == dest:
            continue
        name = _free(dest, os.path.basename(src))
        target = os.path.join(dest, name)
        if move:
            shutil.move(src, target)
        else:
            _copy(src, target)
        done.append(name)
    return {"done": done}


def delete(folder, names, forever=False):
    folder, items = _items(folder, names)
    for p in items:
        _guard(p)
    if folder == TRASH or folder.startswith(TRASH + "/"):
        forever = True
    for p in items:
        if forever:
            shutil.rmtree(p) if os.path.isdir(p) and not os.path.islink(p) else os.unlink(p)
            continue
        box = os.path.join(TRASH, "%d-%s" % (int(time.time()), secrets.token_hex(4)))
        os.makedirs(TRASH, mode=0o700, exist_ok=True)
        os.mkdir(box, 0o700)
        with open(os.path.join(box, "bilgi.json"), "w", encoding="utf-8") as fh:
            json.dump({"path": _text(p), "t": int(time.time())}, fh, ensure_ascii=False)
        shutil.move(p, os.path.join(box, "oge"))
    return {"count": len(items)}


def trash_list():
    out = []
    for box in (os.listdir(TRASH) if os.path.isdir(TRASH) else []):
        try:
            with open(os.path.join(TRASH, box, "bilgi.json"), encoding="utf-8") as fh:
                info = json.load(fh)
            e = entry(os.path.join(TRASH, box), "oge")
        except (OSError, ValueError):
            continue
        out.append({"id": box, "path": info["path"], "at": info["t"], "t": e["t"], "s": e["s"]})
    return {"items": sorted(out, key=lambda x: -x["at"])}


def _box(bid):
    bid = name_ok(bid)
    p = os.path.join(TRASH, bid)
    if not os.path.isfile(os.path.join(p, "bilgi.json")):
        raise ApiError("Çöp kutusunda bulunamadı", 404)
    return p


def trash_restore(ids):
    for bid in ids or []:
        box = _box(bid)
        with open(os.path.join(box, "bilgi.json"), encoding="utf-8") as fh:
            path = clean(json.load(fh)["path"])
        folder = os.path.dirname(path)
        if not os.path.isdir(folder):
            raise ApiError("Eski klasörü yok: %s" % folder)
        shutil.move(os.path.join(box, "oge"), os.path.join(folder, _free(folder, os.path.basename(path))))
        shutil.rmtree(box)
    return {}


def trash_purge(ids):
    for box in [_box(i) for i in ids] if ids else [os.path.join(TRASH, b) for b in (os.listdir(TRASH) if os.path.isdir(TRASH) else [])]:
        shutil.rmtree(box)
    return {}


def chmod(folder, names, mode, recursive=False):
    folder, items = _items(folder, names)
    try:
        value = int(str(mode), 8)
    except ValueError:
        raise ApiError("Geçersiz izin")
    if not 0 <= value <= 0o7777:
        raise ApiError("Geçersiz izin")
    for p in items:
        if p in FIXED:
            raise ApiError("%s sistem klasörü" % p, 403)
        if os.path.islink(p):
            continue
        os.chmod(p, value)
        if recursive and os.path.isdir(p):
            for d, ds, fs in os.walk(p):
                for n in ds:
                    if not os.path.islink(os.path.join(d, n)):
                        os.chmod(os.path.join(d, n), value | ((value & 0o444) >> 2))
                for n in fs:
                    if not os.path.islink(os.path.join(d, n)):
                        os.chmod(os.path.join(d, n), value & ~0o111)
    return {}


def pack(folder, names, name, kind):
    folder, items = _items(folder, names)
    ext = ".tar.gz" if kind == "tar" else ".zip"
    name = name_ok(name)
    name = _free(folder, name if name.endswith(ext) else name + ext)
    out = os.path.join(folder, name)
    os.close(_new(out))
    try:
        if kind == "tar":
            with tarfile.open(out, "w:gz") as t:
                for p in items:
                    t.add(p, arcname=os.path.basename(p), filter=lambda i: None if i.name == name else i)
        else:
            with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, allowZip64=True, strict_timestamps=False) as z:
                for p in items:
                    if os.path.isfile(p):
                        z.write(p, _text(os.path.basename(p)))
                        continue
                    for d, ds, fs in os.walk(p):
                        rel = os.path.relpath(d, folder)
                        if not ds and not fs:
                            z.write(d, _text(rel) + "/")
                        for n in fs:
                            full = os.path.join(d, n)
                            if os.path.isfile(full) and not os.path.islink(full):
                                z.write(full, _text(os.path.join(rel, n)))
    except BaseException:
        os.unlink(out)
        raise
    return {"name": name}


def _spread(top, st):
    """Acilan her sey hedef klasorun sahibine gecer; ozel bitler dusurulur."""
    for d, ds, fs in os.walk(top):
        _own(d, st)
        for n in ds + fs:
            p = os.path.join(d, n)
            _own(p, st)
            if not os.path.islink(p):
                os.chmod(p, stat.S_IMODE(os.lstat(p).st_mode) & 0o777)


def unpack(path, folder_name=None):
    path = clean(path)
    folder = os.path.dirname(path)
    base = os.path.basename(path)
    for e in (".tar.gz", ".tar.bz2", ".tar.xz", ".tgz", ".tar", ".zip"):
        if base.lower().endswith(e):
            stem = base[:-len(e)]
            break
    else:
        raise ApiError("Yalnız zip ve tar açılır")
    st = os.stat(folder)
    tmp = os.path.join(folder, ".agfo-%s.tmp" % secrets.token_hex(8))
    os.mkdir(tmp, 0o700)
    try:
        def inside(n):
            t = os.path.normpath(os.path.join(tmp, n))
            if n.startswith("/") or not (t == tmp or t.startswith(tmp + "/")):
                raise ApiError("Arşivde güvenli olmayan yol var: %s" % n)
        if base.lower().endswith(".zip"):
            with zipfile.ZipFile(path) as z:
                for i in z.infolist():
                    inside(i.filename)
                z.extractall(tmp)
        else:
            with tarfile.open(path) as t:
                keep = []
                for m in t.getmembers():
                    inside(m.name)
                    if m.isfile() or m.isdir():  # baglanti ve aygitlar acilmaz
                        m.mode = (m.mode & 0o777) | (0o700 if m.isdir() else 0o600)
                        keep.append(m)
                t.extractall(tmp, members=keep)
        _spread(tmp, st)
        os.chmod(tmp, 0o755)
        name = _free(folder, name_ok(folder_name or stem or "arsiv"))
        os.rename(tmp, os.path.join(folder, name))
    except (zipfile.BadZipFile, tarfile.TarError, RuntimeError) as exc:
        shutil.rmtree(tmp, ignore_errors=True)
        raise ApiError("Arşiv açılamadı: %s" % exc)
    except BaseException:
        shutil.rmtree(tmp, ignore_errors=True)
        raise
    return {"name": name}


def search(path, query, content=False):
    path, query = clean(path), str(query or "").strip().lower()
    if len(query) < 2:
        raise ApiError("En az 2 harf yazın")
    out, end, more, raw = [], time.time() + 12, False, query.encode("utf-8")
    skip = {"/proc", "/sys", "/dev", "/run"}
    for d, ds, fs in os.walk(path):
        ds[:] = [n for n in ds if os.path.join(d, n) not in skip]
        for n in (fs if content else ds + fs):
            full = os.path.join(d, n)
            hit = query in _text(n).lower() if not content else False
            line = None
            if content:
                try:
                    st = os.lstat(full)
                    if stat.S_ISREG(st.st_mode) and st.st_size <= 2 * 1024 * 1024:
                        with open(full, "rb") as fh:
                            data = fh.read()
                        if b"\0" not in data[:4096]:
                            i = data.lower().find(raw)
                            if i >= 0:
                                hit = True
                                a = data.rfind(b"\n", 0, i) + 1
                                line = [data.count(b"\n", 0, i) + 1, data[a:a + 200].split(b"\n")[0].decode("utf-8", "replace").strip()]
                except OSError:
                    continue
            if hit:
                try:
                    e = entry(d, n)
                except OSError:
                    continue
                e["d"] = _text(d)
                if line:
                    e["h"] = line
                out.append(e)
        if len(out) >= 500 or time.time() > end:
            more = True
            break
    return {"path": path, "entries": out[:500], "more": more}


def size(folder, names):
    folder, items = _items(folder, names)
    total = files = 0
    end, more = time.time() + 15, False
    for p in items:
        if os.path.isfile(p):
            total, files = total + os.path.getsize(p), files + 1
            continue
        for d, _, fs in os.walk(p):
            for n in fs:
                try:
                    total += os.lstat(os.path.join(d, n)).st_size
                    files += 1
                except OSError:
                    pass
            if time.time() > end:
                more = True
                break
    return {"size": total, "files": files, "more": more}


def upload(folder, name, offset, total, length, rfile):
    """Parcali yukleme. Ayni dosyanin parcalari sirayla gelir; son parcada yerine tasinir."""
    folder, name = clean(folder), str(name or "")
    rel = [name_ok(x) for x in name.split("/") if x]
    if not rel or not os.path.isdir(folder) or not 0 <= offset <= total or offset + length > total:
        raise ApiError("Geçersiz yükleme")
    owner = os.stat(folder)
    for part in rel[:-1]:  # klasor surukleyip birakma
        folder = os.path.join(folder, part)
        if not os.path.isdir(folder):
            os.mkdir(folder, 0o755)
            _own(folder, owner)
        elif os.path.islink(folder):
            raise ApiError("Geçersiz yükleme")
    tmp = os.path.join(folder, ".%s.agfo-yukleme" % rel[-1][:120])
    flags = os.O_WRONLY | os.O_NOFOLLOW | (os.O_CREAT | os.O_TRUNC if offset == 0 else 0)
    try:
        fd = os.open(tmp, flags, 0o600)
    except FileNotFoundError:
        raise ApiError("Yükleme baştan başlamalı", 409)
    with os.fdopen(fd, "wb") as fh:
        if os.fstat(fh.fileno()).st_size != offset:
            raise ApiError("Yükleme sırası bozuldu", 409)
        fh.seek(offset)
        left = length
        while left > 0:
            data = rfile.read(min(CHUNK, left))
            if not data:
                raise ApiError("Yükleme yarıda kesildi")
            fh.write(data)
            left -= len(data)
    if offset + length < total:
        return {"next": offset + length}
    target = os.path.join(folder, rel[-1])
    if os.path.isdir(target):
        os.unlink(tmp)
        raise ApiError("Bu adda bir klasör var")
    old = os.stat(target) if os.path.isfile(target) and not os.path.islink(target) else None
    os.chmod(tmp, stat.S_IMODE(old.st_mode) if old else 0o644)
    _own(tmp, old or owner)
    os.replace(tmp, target)
    return {"done": rel[-1]}


GET = {
    "list": lambda q: listing(q.get("path")),
    "read": lambda q: read(q.get("path")),
    "search": lambda q: search(q.get("path"), q.get("q"), q.get("content") == "1"),
    "trash": lambda q: trash_list(),
}


def _mk(b, folder):
    base, name = clean(b.get("path")), name_ok(b.get("name"))
    p = os.path.join(base, name)
    if os.path.lexists(p):
        raise ApiError("Bu ad zaten var")
    if folder:
        os.mkdir(p, 0o755)
        _own(p, os.stat(base))
    else:
        os.close(_new(p))
    return {"name": name}


def _rename(b):
    base, items = _items(b.get("path"), [b.get("name")])
    _guard(items[0])
    new = os.path.join(base, name_ok(b.get("to")))
    if os.path.lexists(new):
        raise ApiError("Bu ad zaten var")
    os.rename(items[0], new)
    return {"name": b.get("to")}


POST = {
    "save": lambda b: save(b.get("path"), b.get("content", ""), b.get("mtime"), b.get("enc", "utf-8"), bool(b.get("force"))),
    "mkdir": lambda b: _mk(b, True),
    "touch": lambda b: _mk(b, False),
    "rename": _rename,
    "copy": lambda b: transfer(b.get("path"), b.get("names"), b.get("to"), False),
    "move": lambda b: transfer(b.get("path"), b.get("names"), b.get("to"), True),
    "delete": lambda b: delete(b.get("path"), b.get("names")),
    "chmod": lambda b: chmod(b.get("path"), b.get("names"), b.get("mode"), bool(b.get("recursive"))),
    "zip": lambda b: pack(b.get("path"), b.get("names"), b.get("name"), b.get("kind", "zip")),
    "unzip": lambda b: unpack(b.get("path"), b.get("folder")),
    "size": lambda b: size(b.get("path"), b.get("names")),
    "restore": lambda b: trash_restore(b.get("ids")),
    "purge": lambda b: trash_purge(b.get("ids")),
}
QUIET = {"size"}


def mime(path):
    return mimetypes.guess_type(path)[0] or "application/octet-stream"
