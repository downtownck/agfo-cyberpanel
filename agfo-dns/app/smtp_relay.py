"""AGFO Domain Center: outgoing SMTP account (Amazon SES) for one sender domain.

Runs in the panel front end (root): the password goes from the browser straight into Postfix's
0600 map and never reaches PHP, the logs or any answer. Nothing is written unless Amazon accepts
the sign-in. Python standard library only (3.8+).
"""
import os
import re
import shutil
import smtplib
import ssl
import subprocess
import threading
import time
from email.message import EmailMessage

POSTFIX = os.environ.get("AGFO_POSTFIX_DIR", "/etc/postfix")
BACKUP = os.environ.get("AGFO_SMTP_BACKUP", "/var/lib/agfo/smtp-relay/backups")
MAIL_LOG = "/var/log/mail.log"
REGIONS = ("eu-north-1", "eu-central-1", "eu-west-1", "eu-west-2", "eu-west-3", "eu-south-1",
           "us-east-1", "us-east-2", "us-west-2")
DOMAIN = re.compile(r"^(?=.{3,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
EMAIL = re.compile(r"^[A-Za-z0-9._%+-]{1,64}@(?:[A-Za-z0-9-]+\.)+[A-Za-z]{2,63}$")
_LOCK = threading.Lock()


class RelayError(RuntimeError):
    pass


def _host(region):
    if region not in REGIONS:
        raise RelayError("Bölge geçersiz.")
    return "email-smtp.%s.amazonaws.com" % region


def _read(name):
    try:
        with open(os.path.join(POSTFIX, name), encoding="utf-8") as fh:
            return fh.read().splitlines()
    except FileNotFoundError:
        return []


def _key(line):
    words = line.split(None, 1)
    return words[0] if words else ""


def _value(name, key):
    for line in _read(name):
        if _key(line) == key and len(line.split(None, 1)) == 2:
            return line.split(None, 1)[1].strip()
    return ""


def _write(name, key, value):
    path = os.path.join(POSTFIX, name)
    lines = [x for x in _read(name) if _key(x) != key]
    if value is not None:
        lines.append("%s %s" % (key, value))
    tmp = path + ".agfo-tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write("\n".join(lines) + ("\n" if lines else ""))
    os.replace(tmp, path)
    _run(["postmap", path])


def _run(cmd):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30)
    if res.returncode:
        raise RelayError("Mail sunucusu ayarı yüklenemedi (%s)." % cmd[0])


def _snapshot():
    """Keep the newest five copies of the three maps (root only)."""
    folder = os.path.join(BACKUP, time.strftime("%Y%m%d-%H%M%S"))
    os.makedirs(folder, mode=0o700, exist_ok=True)
    for base in (os.path.dirname(BACKUP), BACKUP):
        os.chmod(base, 0o700)
    for name in ("sasl_passwd", "relay_by_sender", "tls_policy_relay"):
        src = os.path.join(POSTFIX, name)
        if os.path.exists(src):
            shutil.copy2(src, folder)
    for old in sorted(os.listdir(BACKUP))[:-5]:
        shutil.rmtree(os.path.join(BACKUP, old), ignore_errors=True)
    return folder


def _restore(folder):
    for name in os.listdir(folder):
        shutil.copy2(os.path.join(folder, name), os.path.join(POSTFIX, name))
        _run(["postmap", os.path.join(POSTFIX, name)])


def _login(region, user, password):
    with smtplib.SMTP(_host(region), 587, timeout=15) as s:
        s.starttls(context=ssl.create_default_context())
        s.login(user, password)


def status(domain):
    m = re.match(r"^\[email-smtp\.([a-z0-9-]+)\.amazonaws\.com\]:587$", _value("relay_by_sender", "@" + domain))
    cred = _value("sasl_passwd", "@" + domain)
    user = cred.split(":", 1)[0] if cred else ""
    return {"ok": True, "configured": bool(m and user), "region": m.group(1) if m else "",
            "user": user[:4] + "…" + user[-4:] if len(user) > 8 else ""}


def save(domain, region, user, password):
    host = _host(region)
    if not re.match(r"^AKIA[A-Z0-9]{16}$", user):
        raise RelayError("SMTP kullanıcı adı yanlış: AKIA ile başlayan 20 karakter olmalı, %d karakter geldi." % len(user))
    if len(password) != 44 or re.search(r"\s", password):
        raise RelayError("SMTP şifresi yanlış: 44 karakter olmalı, %d karakter geldi." % len(password))
    try:
        _login(region, user, password)
    except smtplib.SMTPAuthenticationError:
        for other in REGIONS:
            if other == region:
                continue
            try:
                _login(other, user, password)
            except (smtplib.SMTPException, OSError):
                continue
            raise RelayError("Bu şifre %s bölgesine ait. Bölgeyi değiştirip yeniden kaydedin." % other)
        raise RelayError("Amazon kullanıcı adını veya şifreyi kabul etmedi.")
    except (smtplib.SMTPException, OSError):
        raise RelayError("Amazon'a bağlanılamadı.")
    with _LOCK:
        folder = _snapshot()
        try:
            _write("tls_policy_relay", "[%s]:587" % host, "secure")
            _write("sasl_passwd", "@" + domain, "%s:%s" % (user, password))
            _write("relay_by_sender", "@" + domain, "[%s]:587" % host)
            _run(["postfix", "reload"])
        except Exception:
            _restore(folder)
            raise
    return dict(status(domain), message="Kaydedildi. Amazon girişi doğrulandı.")


def remove(domain):
    with _LOCK:
        folder = _snapshot()
        try:
            _write("relay_by_sender", "@" + domain, None)
            _write("sasl_passwd", "@" + domain, None)
            _run(["postfix", "reload"])
        except Exception:
            _restore(folder)
            raise
    return dict(status(domain), message="Kaldırıldı.")


def test(domain, to):
    if not EMAIL.match(to):
        raise RelayError("Adres geçersiz.")
    if not status(domain)["configured"]:
        raise RelayError("Önce SMTP bilgilerini kaydedin.")
    msg = EmailMessage()
    msg["From"] = "admin@" + domain
    msg["To"] = to
    msg["Subject"] = domain + " Amazon SES deneme"
    msg.set_content("Bu deneme maili Netcup sunucusundan Amazon SES ile gönderildi.\n")
    try:
        offset = os.path.getsize(MAIL_LOG)
    except OSError:
        offset = 0
    try:
        with smtplib.SMTP("127.0.0.1", 25, timeout=15) as s:
            s.send_message(msg)
    except (smtplib.SMTPException, OSError):
        raise RelayError("Mail sunucusu deneme mailini kabul etmedi.")
    for _ in range(20):
        time.sleep(1)
        try:
            with open(MAIL_LOG, encoding="utf-8", errors="replace") as fh:
                fh.seek(offset)
                lines = fh.read().splitlines()
        except OSError:
            break
        for line in lines:
            if "postfix/smtp[" in line and "to=<%s>" % to in line and "amazonaws.com" in line:
                if "status=sent" in line:
                    return {"ok": True, "message": "Gönderildi: " + to}
                if "not verified" in line:
                    raise RelayError("Amazon reddetti: adres veya alan adı SES'te henüz doğrulanmamış.")
                found = re.search(r"\((.{0,200})", line)
                raise RelayError("Amazon kabul etmedi: " + (found.group(1).rstrip(")") if found else "bilinmiyor"))
    raise RelayError("Sonuç alınamadı. Gelen kutusunu kontrol edin.")


def handle(method, path, body, query):
    """(HTTP status, JSON answer) for /agfo/smtp/<op>."""
    op = path[len("/agfo/smtp/"):]
    domain = str((body if method == "POST" else query).get("domain") or "").strip().lower()
    try:
        if not DOMAIN.match(domain):
            raise RelayError("Alan adı geçersiz.")
        if method == "GET" and op == "status":
            return 200, status(domain)
        if method != "POST":
            return 405, {"ok": False, "error": "method_not_allowed"}
        if op == "save":
            return 200, save(domain, str(body.get("region") or ""), str(body.get("user") or "").strip(),
                             str(body.get("password") or "").strip())
        if op == "test":
            return 200, test(domain, str(body.get("to") or "").strip())
        if op == "remove":
            return 200, remove(domain)
        return 404, {"ok": False, "error": "not_found"}
    except RelayError as exc:
        return 400, {"ok": False, "error": str(exc)}
    except Exception as exc:  # never leak details: they could hold the credentials
        return 500, {"ok": False, "error": "Beklenmeyen hata (%s)." % type(exc).__name__}
