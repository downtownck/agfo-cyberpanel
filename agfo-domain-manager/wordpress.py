"""Clean WordPress installation for an existing CyberPanel website.

Runs on the server that hosts the site (Netcup locally, Hetzner through the
verified SSH transport). Never overwrites an existing WordPress, never deletes
visitor files: anything already in the document root is moved to a private
archive beside it and restored if the installation fails.
"""
import grp
import hashlib
import json
import os
import pwd
import re
import secrets
import shutil
import string
import subprocess
import tempfile
import time
from pathlib import Path

from domain_manager import domain
import web_executor as web

HOME = Path('/home')
VHOSTS = Path('/usr/local/lsws/conf/vhosts')
LSWS = Path('/usr/local/lsws')
STATE = Path('/var/lib/agfo/domain-manager/wordpress')
WP_CLI = '/usr/local/bin/wp'
MYSQL_PASSWORD_FILE = Path('/etc/cyberpanel/mysqlPassword')
LOCALES = ('tr_TR', 'en_US', 'es_ES', 'de_DE', 'fr_FR')
KEEP = {'.well-known'}
HTACCESS = ('# BEGIN WordPress\n<IfModule mod_rewrite.c>\nRewriteEngine On\nRewriteBase /\n'
            'RewriteRule ^index\\.php$ - [L]\nRewriteCond %{REQUEST_FILENAME} !-f\n'
            'RewriteCond %{REQUEST_FILENAME} !-d\nRewriteRule . /index.php [L]\n</IfModule>\n# END WordPress\n')
EMAIL = re.compile(r'^[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,190}\.[A-Za-z]{2,24}$')


class Blocked(web.Blocked):
    pass


def _docroot(name):
    root = HOME / name / 'public_html'
    if not root.is_dir() or root.is_symlink() or (HOME / name).is_symlink():
        raise Blocked('Site bulunamadı: ' + name)
    return root


def _owner(root):
    st = root.stat()
    entry = pwd.getpwuid(st.st_uid)
    if entry.pw_uid == 0:
        raise Blocked('Site kullanıcısı root olamaz')
    return entry


def php_version(name):
    """lsphp of the site, read from its OpenLiteSpeed vhost (e.g. '8.3')."""
    conf = VHOSTS / name / 'vhost.conf'
    try:
        text = conf.read_text(errors='replace')
    except OSError:
        raise Blocked('Site PHP ayarı okunamadı')
    found = re.findall(r'lsphp(\d)(\d+)', text)
    if not found:
        raise Blocked('Site PHP sürümü bulunamadı')
    major, minor = found[0]
    return major + '.' + minor


def php_binary(version):
    path = LSWS / ('lsphp' + version.replace('.', '')) / 'bin' / 'php'
    if not path.is_file():
        raise Blocked('PHP ' + version + ' çalıştırılabilir dosyası yok')
    return str(path)


def _entries(root):
    return sorted(p.name for p in root.iterdir() if p.name not in KEEP)


def preview(name):
    name = domain(name)
    root = _docroot(name)
    user = _owner(root)
    version = php_version(name)
    major, minor = (int(x) for x in version.split('.'))
    blockers = []
    if (root / 'wp-config.php').exists() or (root / 'wp-includes').exists():
        blockers.append('Bu sitede zaten WordPress var')
    if (major, minor) < (8, 1):
        blockers.append('PHP ' + version + ' çok eski; önce 8.1 veya üstüne yükseltin')
    if not Path(WP_CLI).is_file():
        blockers.append('wp-cli bulunamadı (' + WP_CLI + ')')
    files = _entries(root)
    return {'domain': name, 'php': version, 'site_user': user.pw_name,
            'existing_files': files[:50], 'existing_count': len(files),
            'archive': files and str(HOME / name / '.agfo-dm-archive') or '',
            'blockers': blockers, 'fingerprint': _fingerprint(root, version)}


def _fingerprint(root, version):
    rows = []
    for p in sorted(root.iterdir()):
        try:
            st = p.lstat()
            rows.append([p.name, st.st_size, int(st.st_mtime)])
        except OSError:
            rows.append([p.name])
    return hashlib.sha256(json.dumps([rows, version]).encode()).hexdigest()


def _token(length, alphabet=string.ascii_letters + string.digits):
    return ''.join(secrets.choice(alphabet) for _ in range(length))


def _run_as(user, php, argv, root, name, stdin=None, timeout=600):
    env = {'PATH': '/usr/local/bin:/usr/bin:/bin', 'HOME': str(HOME / name), 'USER': user.pw_name,
           'LOGNAME': user.pw_name, 'LANG': 'C.UTF-8', 'LC_ALL': 'C.UTF-8', 'HTTP_HOST': name,
           'WP_CLI_CACHE_DIR': str(HOME / name / '.wp-cli' / 'cache')}

    def demote():
        os.setsid()
        os.initgroups(user.pw_name, user.pw_gid)
        os.setgid(user.pw_gid)
        os.setuid(user.pw_uid)

    full = [php, '-d', 'memory_limit=512M', WP_CLI, '--path=' + str(root)] + argv
    p = subprocess.run(full, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                       env=env, preexec_fn=demote, cwd=str(HOME / name), timeout=timeout, check=False)
    if p.returncode:
        tail = (p.stderr or p.stdout or '').strip().splitlines()[-1:] or ['']
        raise Blocked('wp ' + argv[0] + (' ' + argv[1] if len(argv) > 1 else '') + ' başarısız: ' + tail[0][:200])
    return p.stdout


def _mysql_check(db, user, password):
    fd, path = tempfile.mkstemp(prefix='agfo-dm-', suffix='.cnf')
    try:
        with os.fdopen(fd, 'w') as f:
            f.write('[client]\nuser=%s\npassword="%s"\nhost=localhost\n' % (user, password.replace('"', '')))
        p = subprocess.run(['mysql', '--defaults-extra-file=' + path, '-N', '-e', 'SELECT 1', db],
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30, check=False)
        if p.returncode or p.stdout.strip() != '1':
            raise Blocked('Yeni veritabanına bağlanılamadı')
    finally:
        os.unlink(path)


def _http_ok(name, path):
    p = subprocess.run(['curl', '-sS', '-o', '/dev/null', '-w', '%{http_code}', '--max-time', '20', '--noproxy', '*',
                        '--resolve', name + ':443:127.0.0.1', 'https://' + name + path],
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, timeout=30, check=False)
    return p.stdout.strip()


def _chown_tree(root, uid, gid):
    for base, dirs, files in os.walk(str(root)):
        for n in dirs + files:
            p = os.path.join(base, n)
            if not os.path.islink(p):
                os.chown(p, uid, gid)


def install(item):
    """item: domain, title, email, locale, fingerprint, archive (bool). Returns result + credentials."""
    name = domain(item['domain'])
    title = str(item.get('title') or name).strip()[:120]
    email = str(item.get('email') or '').strip()
    locale = str(item.get('locale') or 'tr_TR')
    if not EMAIL.match(email):
        raise Blocked('Geçerli bir yönetici e-postası girin')
    if locale not in LOCALES:
        raise Blocked('Dil desteklenmiyor')
    if any(c in title for c in '\r\n\x00'):
        raise Blocked('Başlık geçersiz')
    info = preview(name)
    if info['blockers']:
        raise Blocked(info['blockers'][0])
    if item.get('fingerprint') != info['fingerprint']:
        raise Blocked('Site plan sonrasında değişti; yeniden planlayın')
    if info['existing_count'] and not item.get('archive'):
        raise Blocked('Mevcut dosyaların arşive taşınması onaylanmadı')
    root = _docroot(name)
    user = _owner(root)
    php = php_binary(info['php'])
    stamp = time.strftime('%Y%m%d-%H%M%S', time.gmtime())
    archive = HOME / name / '.agfo-dm-archive' / stamp
    moved, db = [], None
    steps = []
    try:
        # 1. Archive existing files (moved, never deleted).
        if info['existing_count']:
            archive.mkdir(parents=True, mode=0o700)
            os.chown(str(archive.parent), user.pw_uid, user.pw_gid)
            os.chown(str(archive), user.pw_uid, user.pw_gid)
            for n in _entries(root):
                shutil.move(str(root / n), str(archive / n))
                moved.append(n)
            steps.append('arşiv')
        # 2. Database through CyberPanel; verified by connecting with the new credentials.
        short = re.sub(r'[^a-z0-9]', '', name.split('.')[0])[:8] or 'site'
        db = short + '_wp' + _token(4, string.ascii_lowercase + string.digits)
        db_pass = _token(32)
        web.cp_result(web.command(['cyberpanel', 'createDatabase', '--databaseWebsite', name, '--dbName', db,
                                   '--dbUsername', db, '--dbPassword', db_pass], 180))
        _mysql_check(db, db, db_pass)
        steps.append('veritabanı')
        # 3. WordPress files and configuration as the site user with the site's PHP.
        _run_as(user, php, ['core', 'download', '--locale=' + locale], root, name, timeout=900)
        _run_as(user, php, ['config', 'create', '--dbname=' + db, '--dbuser=' + db, '--dbhost=localhost',
                            '--prompt=dbpass'], root, name, stdin=db_pass + '\n')
        _run_as(user, php, ['config', 'set', 'DISALLOW_FILE_EDIT', 'true', '--raw'], root, name)
        steps.append('dosyalar')
        # 4. Installation with a generated administrator (never "admin").
        admin = 'agfo-' + _token(6, string.ascii_lowercase + string.digits)
        admin_pass = _token(24)
        _run_as(user, php, ['core', 'install', '--url=https://' + name, '--title=' + title,
                            '--admin_user=' + admin, '--admin_email=' + email, '--skip-email',
                            '--prompt=admin_password'], root, name, stdin=admin_pass + '\n')
        steps.append('kurulum')
        # 5. Basic settings.
        _run_as(user, php, ['rewrite', 'structure', '/%postname%/'], root, name)
        htaccess = root / '.htaccess'
        if not htaccess.exists():
            htaccess.write_text(HTACCESS)
        _run_as(user, php, ['option', 'update', 'timezone_string', 'Europe/Istanbul'], root, name)
        _run_as(user, php, ['option', 'update', 'blog_public', '0'], root, name)
        ids = _run_as(user, php, ['post', 'list', '--post_type=post,page', '--format=ids'], root, name).split()
        if ids:
            _run_as(user, php, ['post', 'delete', '--force'] + ids, root, name)
        steps.append('ayarlar')
        # 6. Permissions (CyberPanel layout: files user-owned, docroot user:nogroup 0750).
        _chown_tree(root, user.pw_uid, user.pw_gid)
        for base, dirs, files in os.walk(str(root)):
            for n in dirs:
                p = os.path.join(base, n)
                if not os.path.islink(p):
                    os.chmod(p, 0o755)
            for n in files:
                p = os.path.join(base, n)
                if not os.path.islink(p):
                    os.chmod(p, 0o644)
        os.chmod(str(root / 'wp-config.php'), 0o640)
        try:
            os.chown(str(root), user.pw_uid, grp.getgrnam('nogroup').gr_gid)
        except KeyError:
            pass
        os.chmod(str(root), 0o750)
        # 7. Verification.
        _run_as(user, php, ['core', 'is-installed'], root, name)
        home, login = _http_ok(name, '/'), _http_ok(name, '/wp-login.php')
        if home != '200' or login != '200':
            raise Blocked('Site yanıtı beklenen gibi değil (ana sayfa %s, giriş %s)' % (home, login))
        steps.append('doğrulama')
    except Exception as exc:
        _rollback(name, root, archive, moved, db)
        if isinstance(exc, web.Blocked):
            raise
        raise Blocked('Kurulum durdu (' + type(exc).__name__ + '); değişiklikler geri alındı')
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    record = {'domain': name, 'installed_at': time.time(), 'admin_user': admin, 'database': db,
              'archive': str(archive) if moved else '', 'php': info['php'], 'locale': locale}
    (STATE / (name + '.json')).write_text(json.dumps(record, indent=2))
    os.chmod(str(STATE / (name + '.json')), 0o600)
    return {'domain': name, 'ok': True, 'mode': 'wordpress', 'steps': steps, 'admin_user': admin,
            'archive': record['archive'], 'url': 'https://' + name + '/wp-admin/',
            'credentials': {'user': admin, 'password': admin_pass}}


def _rollback(name, root, archive, moved, db):
    if db:
        try:
            web.command(['cyberpanel', 'deleteDatabase', '--dbName', db], 180)
        except Exception:
            pass
    try:
        for p in list(root.iterdir()):
            if p.name in KEEP or p.name in moved:
                continue
            if p.is_dir() and not p.is_symlink():
                shutil.rmtree(str(p))
            else:
                p.unlink()
        for n in moved:
            shutil.move(str(archive / n), str(root / n))
        if moved and archive.is_dir() and not any(archive.iterdir()):
            archive.rmdir()
    except OSError:
        pass
