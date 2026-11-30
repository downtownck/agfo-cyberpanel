"""Safe website removal: deactivate (default), reactivate, or permanent delete with backup.

Runs on the server hosting the site. Deactivation moves the site's files into a
private folder beside it and shows a maintenance page; nothing is deleted.
Permanent deletion first writes a file archive and database dumps outside the
site's home, then calls CyberPanel and reports exactly what remained.
"""
import gzip
import json
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from pathlib import Path

from domain_manager import domain
import web_executor as web

HOME = Path('/home')
VHOSTS = Path('/usr/local/lsws/conf/vhosts')
ARCHIVES = Path('/var/lib/agfo/domain-manager/site-archives')
RETAIN_DAYS = 30
PROTECTED = {'agfo.app', 'agfocert.net', 'ns1.agfocert.net', 'ns2.agfocert.net', 'agfocert.com',
             'agfocert.es', 'panlectic.info', 'mail.agfo.app', 'webmail.agfo.app'}
MARK = 'agfo-dm-maintenance'
PAGE = ('<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><meta name="robots" content="noindex">'
        '<meta name="viewport" content="width=device-width,initial-scale=1"><title>Bakımda</title>'
        '<style>body{margin:0;min-height:100vh;display:flex;align-items:center;justify-content:center;'
        'font:17px system-ui,sans-serif;background:#f5f7fa;color:#1f2933}</style></head>'
        '<body><!-- ' + MARK + ' --><p>Bu site geçici olarak kapalı.</p></body></html>\n')


class Blocked(web.Blocked):
    pass


def _check(name, extra_protected=()):
    name = domain(name)
    if name in PROTECTED or name in set(extra_protected):
        raise Blocked('Korumalı alan adı: ' + name)
    root = HOME / name / 'public_html'
    if not root.is_dir() or root.is_symlink() or (HOME / name).is_symlink():
        raise Blocked('Site bulunamadı: ' + name)
    return name, root


def _cp_db(sql):
    import dns_sync
    return dns_sync.db(sql)


def databases(name):
    sql = ("SELECT d.dbName FROM databases_databases d JOIN websiteFunctions_websites w ON d.website_id=w.id "
           "WHERE w.domain='" + name + "'")
    try:
        return [x.strip() for x in _cp_db(sql).splitlines() if x.strip()]
    except Exception:
        return None


def mailboxes(name):
    sql = "SELECT email FROM e_users WHERE emailOwner_id='" + name + "'"
    try:
        return [x.strip() for x in _cp_db(sql).splitlines() if x.strip()]
    except Exception:
        return None


def _zones():
    import dns_sync
    try:
        return dns_sync.zones()
    except Exception:
        return {}


def state(name, root):
    disabled = sorted(p.name for p in (HOME / name / '.agfo-dm-disabled').glob('*')) if (HOME / name / '.agfo-dm-disabled').is_dir() else []
    index = root / 'index.html'
    active = not (index.is_file() and MARK in index.read_text(errors='replace')[:2000])
    return {'active': active, 'disabled_sets': disabled}


def preview(name, extra_protected=()):
    name, root = _check(name, extra_protected)
    files = sorted(p.name for p in root.iterdir())
    size = 0
    for base, _, names in os.walk(str(root)):
        for n in names:
            try:
                size += os.lstat(os.path.join(base, n)).st_size
            except OSError:
                pass
    dbs = databases(name)
    mails = mailboxes(name)
    zone = _zones().get(name)
    return dict(state(name, root), domain=name, files=files[:30], file_count=len(files), size=size,
                wordpress=(root / 'wp-config.php').is_file(), databases=dbs, mailboxes=mails,
                local_zone=zone['kind'] if zone else None)


def _owner(root):
    st = root.stat()
    return st.st_uid, st.st_gid


def deactivate(name, extra_protected=()):
    name, root = _check(name, extra_protected)
    if not state(name, root)['active']:
        raise Blocked('Site zaten pasif')
    uid, gid = _owner(root)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    target = HOME / name / '.agfo-dm-disabled' / stamp
    target.mkdir(parents=True, mode=0o700)
    os.chown(str(target.parent), uid, gid)
    os.chown(str(target), uid, gid)
    moved = []
    try:
        for p in sorted(root.iterdir()):
            if p.name == '.well-known':
                continue
            shutil.move(str(p), str(target / p.name))
            moved.append(p.name)
        page = root / 'index.html'
        page.write_text(PAGE)
        os.chown(str(page), uid, gid)
        os.chmod(str(page), 0o644)
    except Exception:
        for n in moved:
            shutil.move(str(target / n), str(root / n))
        raise
    return {'domain': name, 'ok': True, 'mode': 'deactivate', 'moved': len(moved), 'kept_in': str(target)}


def reactivate(name, extra_protected=()):
    name, root = _check(name, extra_protected)
    st = state(name, root)
    if st['active'] or not st['disabled_sets']:
        raise Blocked('Pasif site bulunamadı')
    source = HOME / name / '.agfo-dm-disabled' / st['disabled_sets'][-1]
    page = root / 'index.html'
    if page.is_file() and MARK in page.read_text(errors='replace')[:2000]:
        page.unlink()
    for p in sorted(source.iterdir()):
        if (root / p.name).exists():
            raise Blocked('Geri açma çakışması: ' + p.name)
    for p in sorted(source.iterdir()):
        shutil.move(str(p), str(root / p.name))
    source.rmdir()
    return {'domain': name, 'ok': True, 'mode': 'reactivate'}


def _defaults():
    pw = Path('/etc/cyberpanel/mysqlPassword').read_text().splitlines()[0].strip()
    fd, path = tempfile.mkstemp(prefix='agfo-dm-', suffix='.cnf')
    with os.fdopen(fd, 'w') as f:
        f.write('[client]\nuser=root\npassword="%s"\n' % pw.replace('"', ''))
    return path


def _cleanup_old():
    if not ARCHIVES.is_dir():
        return
    limit = time.time() - RETAIN_DAYS * 86400
    for site in ARCHIVES.iterdir():
        for item in site.iterdir() if site.is_dir() else []:
            try:
                if item.stat().st_mtime < limit:
                    shutil.rmtree(str(item)) if item.is_dir() else item.unlink()
            except OSError:
                pass


def delete(name, confirm, extra_protected=()):
    """Permanent delete. Requires the domain typed again. Backup first, then CyberPanel."""
    name, root = _check(name, extra_protected)
    if str(confirm or '').strip().lower() != name:
        raise Blocked('Silme onayı için alan adını aynen yazın')
    _cleanup_old()
    before = preview(name, extra_protected)
    stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    folder = ARCHIVES / name / stamp
    folder.mkdir(parents=True, mode=0o700)
    # 1. File archive of the whole site home (outside it, root only).
    with tarfile.open(str(folder / 'files.tar.gz'), 'w:gz') as tar:
        tar.add(str(HOME / name), arcname=name)
    if not tarfile.is_tarfile(str(folder / 'files.tar.gz')):
        raise Blocked('Dosya arşivi doğrulanamadı; silme yapılmadı')
    # 2. Database dumps.
    dumped = []
    if before['databases'] is None:
        raise Blocked('Site veritabanları okunamadı; silme yapılmadı')
    if before['databases']:
        defaults = _defaults()
        try:
            for db in before['databases']:
                if not re.fullmatch(r'[A-Za-z0-9_]{1,64}', db):
                    raise Blocked('Beklenmeyen veritabanı adı')
                out = folder / (db + '.sql.gz')
                p = subprocess.run(['mysqldump', '--defaults-extra-file=' + defaults, '--single-transaction',
                                    '--routines', '--triggers', db], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   timeout=1800, check=False)
                if p.returncode or not p.stdout:
                    raise Blocked('Veritabanı yedeği alınamadı (' + db + '); silme yapılmadı')
                with gzip.open(str(out), 'wb') as f:
                    f.write(p.stdout)
                dumped.append(db)
        finally:
            os.unlink(defaults)
    (folder / 'before.json').write_text(json.dumps(before, indent=2))
    for p in folder.iterdir():
        os.chmod(str(p), 0o600)
    # 3. CyberPanel deletion and measured result.
    web.cp_result(web.command(['cyberpanel', 'deleteWebsite', '--domainName', name], 900))
    after = {'home': (HOME / name).exists(), 'vhost': (VHOSTS / name).exists(),
             'databases': [d for d in (databases(name) or []) if d in before['databases']],
             'databases_present': [d for d in before['databases'] if _db_exists(d)],
             'mailboxes': mailboxes(name) or [], 'local_zone': (_zones().get(name) or {}).get('kind')}
    (folder / 'after.json').write_text(json.dumps(after, indent=2))
    os.chmod(str(folder / 'after.json'), 0o600)
    if after['home'] or after['vhost']:
        raise Blocked('CyberPanel silme sonrası site dosyaları hâlâ duruyor; yedek: ' + str(folder))
    return {'domain': name, 'ok': True, 'mode': 'delete', 'backup': str(folder), 'dumped': dumped,
            'remaining': after, 'retain_days': RETAIN_DAYS}


def _db_exists(db):
    try:
        return bool(_cp_db("SELECT SCHEMA_NAME FROM information_schema.SCHEMATA WHERE SCHEMA_NAME='" + db + "'").strip())
    except Exception:
        return False
