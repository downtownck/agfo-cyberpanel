#!/usr/bin/env python3
"""AGFO Mail Gate: domain-scoped proxy in front of the Purelymail API.

The Purelymail API token can manage the whole account. This service keeps the
token in a root/service-only file and lets local clients (WordPress sites)
manage only the domains bound to their own client key.

Server : python3 gate.py serve            (systemd, 127.0.0.1 only)
CLI    : agfo-mail-gate <command>          (root)
Python 3.8+ standard library only.
"""
import argparse
import getpass
import hashlib
import hmac
import json
import os
import pwd
import re
import secrets
import sys
import threading
import time
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from socketserver import ThreadingMixIn

APP_VERSION = "1.3.1"
STATE_DIR = os.environ.get("AGFO_MAILGATE_STATE", "/var/lib/agfo/mail-gate")
CONFIG = os.path.join(STATE_DIR, "config.json")
AUDIT = os.path.join(STATE_DIR, "audit.log")
SERVICE_USER = "agfo-mailgate"
BIND = "127.0.0.1"
PORT = int(os.environ.get("AGFO_MAILGATE_PORT", "18127"))
PM_BASE = os.environ.get("AGFO_MAILGATE_PM_BASE", "https://purelymail.com/api/v0/")
MAX_BODY = 16384
LOCAL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9._-]{0,62})$")
DOMAIN_RE = re.compile(r"^(?=.{3,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)+$")
MIN_PASSWORD = 10

_lock = threading.Lock()
_fail = {}


# ------------------------------------------------------------------ config
def load_config():
    try:
        with open(CONFIG, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except FileNotFoundError:
        data = {}
    data.setdefault("token", "")
    data.setdefault("clients", {})
    return data


def save_config(data):
    os.makedirs(STATE_DIR, mode=0o700, exist_ok=True)
    tmp = CONFIG + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, sort_keys=True)
    _chown_service(tmp)
    os.replace(tmp, CONFIG)


def _chown_service(path):
    if os.geteuid() != 0:
        return
    try:
        pw = pwd.getpwnam(SERVICE_USER)
        os.chown(path, pw.pw_uid, pw.pw_gid)
    except KeyError:
        pass


def audit(client, actor, op, target, ok, detail=""):
    row = {
        "ts": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "client": client, "actor": actor[:80], "op": op,
        "target": target[:160], "ok": bool(ok), "detail": str(detail)[:300],
    }
    try:
        with _lock:
            fd = os.open(AUDIT, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "a", encoding="utf-8") as fh:
                fh.write(json.dumps(row, ensure_ascii=False) + "\n")
    except OSError:
        pass


def key_hash(key):
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def find_client(cfg, key):
    if not key:
        return None, None
    h = key_hash(key)
    for name, c in cfg["clients"].items():
        if hmac.compare_digest(c.get("key_sha256", ""), h):
            return name, c
    return None, None


# --------------------------------------------------------------- purelymail
class GateError(Exception):
    def __init__(self, message, status=400):
        Exception.__init__(self, message)
        self.status = status


def pm_call(token, endpoint, payload):
    if not token:
        raise GateError("Purelymail anahtarı tanımlı değil.", 503)
    req = urllib.request.Request(
        PM_BASE + endpoint,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json", "Accept": "application/json",
                 "Purelymail-Api-Token": token, "User-Agent": "agfo-mail-gate/" + APP_VERSION},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            raw = resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as exc:
        raw = exc.read().decode("utf-8", "replace")
    except (urllib.error.URLError, OSError) as exc:
        raise GateError("Purelymail'e ulaşılamadı: %s" % exc, 502)
    try:
        data = json.loads(raw)
    except ValueError:
        raise GateError("Purelymail yanıtı okunamadı.", 502)
    if isinstance(data, dict) and data.get("type") == "error" or (isinstance(data, dict) and "error" in data):
        err = data.get("error") or data
        msg = err.get("message") if isinstance(err, dict) else str(err)
        code = err.get("code") if isinstance(err, dict) else ""
        raise GateError("Purelymail: %s" % (msg or code or "hata"), 502)
    return data.get("result", {}) if isinstance(data, dict) else {}


# --------------------------------------------------------------- operations
_dom_cache = {"t": 0.0, "list": []}


def account_domains(token):
    """Domains on the Purelymail account (cached 5 min)."""
    with _lock:
        if time.time() - _dom_cache["t"] < 300 and _dom_cache["list"]:
            return list(_dom_cache["list"])
    res = pm_call(token, "listDomains", {})
    rows = res.get("domains", []) if isinstance(res, dict) else []
    names = sorted({(r.get("name") if isinstance(r, dict) else str(r)).lower() for r in rows if r})
    with _lock:
        _dom_cache["t"] = time.time()
        _dom_cache["list"] = names
    return names


def _domains(client, token=None):
    if client.get("all_domains"):
        return account_domains(token) if token else []
    return [d.lower() for d in client.get("domains", [])]


def _split(address):
    address = (address or "").strip().lower()
    if address.count("@") != 1:
        raise GateError("Geçersiz adres.")
    local, domain = address.split("@")
    if not LOCAL_RE.match(local) or not DOMAIN_RE.match(domain):
        raise GateError("Geçersiz adres.")
    return local, domain, address


def _own(token, client, address):
    local, domain, address = _split(address)
    if domain not in _domains(client, token):
        raise GateError("Bu alan adı için yetkiniz yok.", 403)
    return local, domain, address


def _password(pw):
    if not isinstance(pw, str) or len(pw) < MIN_PASSWORD or len(pw) > 200:
        raise GateError("Şifre en az %d karakter olmalı." % MIN_PASSWORD)
    return pw


def op_list(token, client, body):
    res = pm_call(token, "listUser", {})
    users = res.get("users", []) if isinstance(res, dict) else []
    doms = _domains(client, token)
    out = sorted(u.lower() for u in users if isinstance(u, str) and u.lower().rsplit("@", 1)[-1] in doms)
    return {"users": out, "domains": doms, "protected": sorted(client.get("protected", []))}


def op_create(token, client, body):
    local = (body.get("local") or "").strip().lower()
    doms = _domains(client, token)
    domain = (body.get("domain") or (doms[0] if doms else "")).strip().lower()
    _own(token, client, "%s@%s" % (local, domain))
    pw = _password(body.get("password"))
    pm_call(token, "createUser", {
        "userName": local, "domainName": domain, "password": pw,
        "enablePasswordReset": False, "enableSearchIndexing": True, "sendWelcomeEmail": False,
    })
    return {"address": "%s@%s" % (local, domain)}


def op_delete(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    if address in [p.lower() for p in client.get("protected", [])]:
        raise GateError("Bu adres korumalı, silinemez.", 403)
    pm_call(token, "deleteUser", {"userName": address})
    return {"address": address}


def op_password(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    pw = _password(body.get("password"))
    pm_call(token, "modifyUser", {"userName": address, "newPassword": pw})
    return {"address": address}


def op_domains(token, client, body):
    return {"domains": _domains(client, token)}


def _domain_arg(token, client, body, must_exist=True):
    domain = (body.get("domain") or "").strip().lower()
    if not DOMAIN_RE.match(domain):
        raise GateError("Geçersiz alan adı.")
    if must_exist and domain not in _domains(client, token):
        raise GateError("Bu alan adı için yetkiniz yok ya da Purelymail'de kayıtlı değil.", 403)
    return domain


def op_domain_status(token, client, body):
    domain = (body.get("domain") or "").strip().lower()
    if not DOMAIN_RE.match(domain):
        raise GateError("Geçersiz alan adı.")
    if not client.get("all_domains") and domain not in _domains(client, token):
        raise GateError("Bu alan adı için yetkiniz yok.", 403)
    res = pm_call(token, "listDomains", {})
    for r in (res.get("domains", []) if isinstance(res, dict) else []):
        if isinstance(r, dict) and str(r.get("name", "")).lower() == domain:
            dns = r.get("dnsSummary") or {}
            return {"registered": True, "domain": domain,
                    "dns": {k: bool(dns.get(k)) for k in ("passesMx", "passesSpf", "passesDkim", "passesDmarc")},
                    "allowAccountReset": bool(r.get("allowAccountReset")),
                    "symbolicSubaddressing": bool(r.get("symbolicSubaddressing"))}
    return {"registered": False, "domain": domain}


def op_recheck(token, client, body):
    domain = _domain_arg(token, client, body)
    pm_call(token, "updateDomainSettings", {"name": domain, "recheckDns": True})
    with _lock:
        _dom_cache["t"] = 0.0
    return op_domain_status(token, client, {"domain": domain})


def op_ownership_code(token, client, body):
    if not client.get("all_domains"):
        raise GateError("Bu işlem için tüm alan adları yetkisi gerekir.", 403)
    res = pm_call(token, "getOwnershipCode", {})
    return {"code": res.get("code", "") if isinstance(res, dict) else ""}


def op_add_domain(token, client, body):
    if not client.get("all_domains"):
        raise GateError("Bu işlem için tüm alan adları yetkisi gerekir.", 403)
    domain = _domain_arg(token, client, body, must_exist=False)
    pm_call(token, "addDomain", {"domainName": domain})
    with _lock:
        _dom_cache["t"] = 0.0
    return {"domain": domain}


def _rules(token, domain):
    res = pm_call(token, "listRoutingRules", {})
    out = []
    for r in (res.get("rules", []) if isinstance(res, dict) else []):
        if isinstance(r, dict) and str(r.get("domainName", "")).lower() == domain:
            out.append({"id": r.get("id"), "matchUser": r.get("matchUser", ""), "prefix": bool(r.get("prefix")),
                        "catchall": bool(r.get("catchall")), "targets": list(r.get("targetAddresses") or [])})
    return out


def op_rules(token, client, body):
    domain = _domain_arg(token, client, body)
    return {"rules": _rules(token, domain)}


EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[a-z0-9.-]{3,253}$", re.I)


def op_rule_create(token, client, body):
    domain = _domain_arg(token, client, body)
    catchall = bool(body.get("catchall"))
    # Purelymail reads an empty name without "prefix" as an exact (and so never matching) address
    prefix = catchall or bool(body.get("prefix"))
    match = "" if catchall else (body.get("matchUser") or "").strip().lower()
    if not catchall and not LOCAL_RE.match(match):
        raise GateError("Geçersiz adres adı.")
    targets = [t.strip().lower() for t in (body.get("targets") or []) if isinstance(t, str) and t.strip()]
    if not targets or len(targets) > 20 or not all(EMAIL_RE.match(t) for t in targets):
        raise GateError("Hedef adres(ler) geçersiz.")
    pm_call(token, "createRoutingRule", {"domainName": domain, "prefix": prefix, "matchUser": match,
                                         "targetAddresses": targets, "catchall": catchall})
    return {"domain": domain, "matchUser": match, "targets": targets}


def op_rule_delete(token, client, body):
    domain = _domain_arg(token, client, body)
    try:
        rid = int(body.get("id"))
    except (TypeError, ValueError):
        raise GateError("Geçersiz kural.")
    if rid not in [r["id"] for r in _rules(token, domain)]:
        raise GateError("Kural bu alan adına ait değil.", 403)
    pm_call(token, "deleteRoutingRule", {"routingRuleId": rid})
    return {"id": rid}


# ---- Purelymail user details (API: getUser, modifyUser, password reset methods, app passwords)
USER_FLAGS = {"search": "enableSearchIndexing", "reset": "enablePasswordReset", "mfa": "requireTwoFactorAuthentication"}
PHONE_RE = re.compile(r"^\+?[0-9][0-9 ()-]{5,24}$")


def _text(value, limit=80):
    return re.sub(r"[\x00-\x1f\x7f]+", " ", str(value or "")).strip()[:limit]


def op_user(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    res = pm_call(token, "getUser", {"userName": address})
    res = res if isinstance(res, dict) else {}
    methods = []
    for m in res.get("resetMethods") or []:
        if isinstance(m, dict):
            methods.append({"type": str(m.get("type") or "").lower(), "target": str(m.get("target") or ""),
                            "description": str(m.get("description") or ""), "mfa": bool(m.get("allowMfaReset"))})
    return {"address": address, "search": bool(res.get("enableSearchIndexing")), "reset": bool(res.get("recoveryEnabled")),
            "mfa": bool(res.get("requireTwoFactorAuthentication")), "spam": bool(res.get("enableSpamFiltering")),
            "methods": methods}


def op_user_set(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    change = {api: body[key] for key, api in USER_FLAGS.items() if isinstance(body.get(key), bool)}
    if not change:
        raise GateError("Değişecek ayar yok.")
    pm_call(token, "modifyUser", dict(change, userName=address))
    return {"address": address}


def op_rename(token, client, body):
    _, domain, address = _own(token, client, body.get("address"))
    if address in [p.lower() for p in client.get("protected", [])]:
        raise GateError("Bu adres korumalı, değiştirilemez.", 403)
    _, new_domain, new = _own(token, client, body.get("new"))
    if new == address:
        raise GateError("Yeni ad eskisiyle aynı.")
    if new_domain != domain:
        raise GateError("Alan adı değiştirilemez.")
    if new in [str(u).lower() for u in (pm_call(token, "listUser", {}) or {}).get("users", [])]:
        raise GateError("Bu adres zaten var.")
    pm_call(token, "modifyUser", {"userName": address, "newUserName": new})
    return {"address": new, "old": address}


def op_reset_add(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    target = _text(body.get("target"), 254)
    kind = "email" if "@" in target else "phone"
    if not (EMAIL_RE if kind == "email" else PHONE_RE).match(target):
        raise GateError("E-posta adresi ya da telefon geçersiz.")
    pm_call(token, "upsertPasswordReset", {"userName": address, "type": kind, "target": target,
                                           "description": _text(body.get("description")), "allowMfaReset": bool(body.get("mfa"))})
    return {"address": address}


def op_reset_delete(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    pm_call(token, "deletePasswordReset", {"userName": address, "target": _text(body.get("target"), 254)})
    return {"address": address}


def op_app_password(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    res = pm_call(token, "createAppPassword", {"userHandle": address, "name": _text(body.get("name")) or "AGFO"})
    secret = res.get("appPassword", "") if isinstance(res, dict) else ""
    if not secret:
        raise GateError("Purelymail uygulama şifresi döndürmedi.", 502)
    return {"address": address, "password": secret}


def op_app_password_delete(token, client, body):
    _, _, address = _own(token, client, body.get("address"))
    secret = str(body.get("password") or "").strip()
    if not secret or len(secret) > 200:
        raise GateError("Uygulama şifresi gerekli.")
    pm_call(token, "deleteAppPassword", {"userName": address, "appPassword": secret})
    return {"address": address}


def op_domain_set(token, client, body):
    domain = _domain_arg(token, client, body)
    change = {k: body[k] for k in ("allowAccountReset", "symbolicSubaddressing") if isinstance(body.get(k), bool)}
    if not change:
        raise GateError("Değişecek ayar yok.")
    pm_call(token, "updateDomainSettings", dict(change, name=domain))
    return {"domain": domain}


def op_credit(token, client, body):
    if not client.get("all_domains"):
        raise GateError("Bu işlem için tüm alan adları yetkisi gerekir.", 403)
    res = pm_call(token, "checkAccountCredit", {})
    return {"credit": str(res.get("credit", "")) if isinstance(res, dict) else ""}


OPS = {"domain_status": op_domain_status, "recheck": op_recheck, "ownership_code": op_ownership_code,
       "add_domain": op_add_domain, "rules": op_rules, "rule_create": op_rule_create, "rule_delete": op_rule_delete,
       "domains": op_domains, "list": op_list, "create": op_create, "delete": op_delete, "password": op_password,
       "user": op_user, "user_set": op_user_set, "rename": op_rename, "reset_add": op_reset_add, "reset_delete": op_reset_delete,
       "app_password": op_app_password, "app_password_delete": op_app_password_delete, "domain_set": op_domain_set,
       "credit": op_credit}


READ_OPS = ("list", "domains", "domain_status", "rules", "ownership_code", "user", "credit")


# ------------------------------------------------------------------- server
class Server(ThreadingMixIn, HTTPServer):
    daemon_threads = True
    allow_reuse_address = True


class Handler(BaseHTTPRequestHandler):
    server_version = "agfo-mail-gate/" + APP_VERSION
    sys_version = ""

    def log_message(self, fmt, *args):  # quiet; audit log has the useful part
        pass

    def _send(self, status, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path == "/health":
            return self._send(200, {"ok": True, "version": APP_VERSION})
        return self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self):
        m = re.match(r"^/v1/([a-z_]+)$", self.path)
        if not m or m.group(1) not in OPS:
            return self._send(404, {"ok": False, "error": "Bilinmeyen işlem."})
        ip = self.client_address[0]
        now = time.time()
        recent = [t for t in _fail.get(ip, []) if now - t < 300]
        if len(recent) >= 20:
            return self._send(429, {"ok": False, "error": "Çok fazla hatalı deneme."})
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            length = 0
        if length > MAX_BODY:
            return self._send(413, {"ok": False, "error": "İstek çok büyük."})
        try:
            body = json.loads(self.rfile.read(length).decode("utf-8") or "{}") if length else {}
            if not isinstance(body, dict):
                raise ValueError
        except ValueError:
            return self._send(400, {"ok": False, "error": "Geçersiz istek."})
        cfg = load_config()
        name, client = find_client(cfg, self.headers.get("X-Mail-Gate-Key", ""))
        if not client:
            _fail[ip] = recent + [now]
            audit("-", "-", m.group(1), "", False, "auth")
            return self._send(401, {"ok": False, "error": "Yetkisiz."})
        actor = (self.headers.get("X-Mail-Gate-Actor", "") or "")[:80]
        op = m.group(1)
        target = body.get("address") or ""
        if op == "create":
            target = "%s@%s" % (body.get("local", ""), body.get("domain") or "")
        try:
            result = OPS[op](cfg["token"], client, body)
        except GateError as exc:
            if op not in READ_OPS:
                audit(name, actor, op, target, False, exc)
            return self._send(exc.status, {"ok": False, "error": str(exc)})
        except Exception as exc:  # never leak internals or the token
            audit(name, actor, op, target, False, type(exc).__name__)
            return self._send(500, {"ok": False, "error": "Beklenmeyen hata."})
        if op not in READ_OPS:
            audit(name, actor, op, target or body.get("domain", ""), True)
        return self._send(200, {"ok": True, "result": result})


def serve():
    httpd = Server((BIND, PORT), Handler)
    httpd.serve_forever()


# ---------------------------------------------------------------------- CLI
def require_root():
    if os.geteuid() != 0:
        sys.exit("Root gerekli.")


def cmd_token_set(args):
    require_root()
    token = getpass.getpass("Purelymail API anahtarı (görünmez): ").strip() if sys.stdin.isatty() else sys.stdin.readline().strip()
    if len(token) < 20:
        sys.exit("Anahtar kısa görünüyor; kaydedilmedi.")
    try:
        pm_call(token, "listUser", {})
    except GateError as exc:
        sys.exit("Anahtar doğrulanamadı: %s" % exc)
    cfg = load_config()
    cfg["token"] = token
    save_config(cfg)
    print("Anahtar doğrulandı ve kaydedildi.")


def cmd_client_add(args):
    require_root()
    name = args.name.strip().lower()
    doms = [d.strip().lower() for d in (args.domains or "").split(",") if d.strip()]
    if not re.match(r"^[a-z0-9.-]{2,64}$", name) or (not doms and not args.all_domains) or not all(DOMAIN_RE.match(d) for d in doms):
        sys.exit("Geçersiz ad veya alan adı (--domains ya da --all-domains).")
    protected = [p.strip().lower() for p in (args.protect or "").split(",") if p.strip()]
    for p in protected:
        local, domain, _ = _split(p)
        if not args.all_domains and domain not in doms:
            sys.exit("Korumalı adres istemcinin alan adında olmalı: %s" % p)
    cfg = load_config()
    key = "mg_" + secrets.token_urlsafe(32)
    cfg["clients"][name] = {"domains": [] if args.all_domains else doms, "all_domains": bool(args.all_domains),
                            "protected": protected, "key_sha256": key_hash(key),
                            "created": time.strftime("%Y-%m-%d %H:%M:%S")}
    save_config(cfg)
    if args.key_file:
        fd = os.open(args.key_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            fh.write(key)
        print("İstemci anahtarı dosyaya yazıldı: %s" % args.key_file)
    else:
        print(key)


def cmd_client_list(args):
    require_root()
    cfg = load_config()
    print("token: %s" % ("tanımlı" if cfg["token"] else "YOK"))
    for name, c in sorted(cfg["clients"].items()):
        print("%s  domains=%s  protected=%s  created=%s" % (name, "TÜMÜ" if c.get("all_domains") else ",".join(c.get("domains", [])),
                                                             ",".join(c.get("protected", [])) or "-", c.get("created", "")))


def cmd_client_remove(args):
    require_root()
    cfg = load_config()
    if cfg["clients"].pop(args.name.strip().lower(), None) is None:
        sys.exit("Böyle bir istemci yok.")
    save_config(cfg)
    print("Silindi.")


def cmd_status(args):
    try:
        with urllib.request.urlopen("http://%s:%d/health" % (BIND, PORT), timeout=5) as r:
            print(r.read().decode())
    except Exception as exc:
        sys.exit("Servis yanıt vermiyor: %s" % exc)


def main(argv=None):
    p = argparse.ArgumentParser(prog="agfo-mail-gate")
    sub = p.add_subparsers(dest="cmd")
    sub.add_parser("serve")
    sub.add_parser("token-set")
    a = sub.add_parser("client-add")
    a.add_argument("name")
    a.add_argument("--domains", default="")
    a.add_argument("--all-domains", action="store_true")
    a.add_argument("--key-file", default="")
    a.add_argument("--protect", default="")
    sub.add_parser("client-list")
    r = sub.add_parser("client-remove")
    r.add_argument("name")
    sub.add_parser("status")
    sub.add_parser("version")
    args = p.parse_args(argv)
    if args.cmd == "serve":
        return serve()
    table = {"token-set": cmd_token_set, "client-add": cmd_client_add, "client-list": cmd_client_list,
             "client-remove": cmd_client_remove, "status": cmd_status}
    if args.cmd == "version":
        print(APP_VERSION)
        return None
    if args.cmd not in table:
        p.print_help()
        return 1
    return table[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
