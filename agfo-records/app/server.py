#!/usr/bin/env python3
"""AGFO Kayitlar: records of every AGFO site in one screen (standard library only, Python 3.8+).

Records stay on their own site. This service signs each request with the site's key (AGFO Native Forms 6.5+,
/agfo-nif/v1/remote) and merges the answers. People sign in with their AGFO Pano (Vikunja) account; what they
may see is granted here and enforced again by the site for every request.
Listens on 127.0.0.1 only; the web server publishes it under /kayitlar/.
"""
import base64
import concurrent.futures
import hashlib
import hmac
import json
import os
import re
import secrets
import sys
import threading
import time
import unicodedata
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
STATE = os.environ.get("AGFO_REC_STATE", "/var/lib/agfo-records")
CONFIG = os.path.join(STATE, "config.json")
SITES = os.path.join(STATE, "keys", "sites.json")
DATA = os.path.join(STATE, "data")
VERSION = open(os.path.join(HERE, "..", "VERSION"), encoding="utf-8").read().strip()
PREFIX = "/kayitlar"
GROUPS = ("leads", "tickets", "complaints", "feedback", "capa", "applications")
UNIT = 10 ** 9            # shown record id = site number * UNIT + id on the site
PAGE = 50
MAX_ROWS = 500
SESSION_TTL = 14 * 86400
OWNER = 0                 # the owner coming from the Domain Center menu, without a Pano password
OWNER_NAME = "Cemal Gürkan Kara"
LOCK = threading.RLock()
POOL = concurrent.futures.ThreadPoolExecutor(max_workers=32)


class Refused(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message, self.status = message, status


def read_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def write_json(path, value):
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


def config():
    return read_json(CONFIG, {})


# ---------------------------------------------------------------- people
def people():
    return read_json(os.path.join(DATA, "people.json"), {"admins": [], "people": {}})


def save_people(value):
    write_json(os.path.join(DATA, "people.json"), value)


def known(user):
    """Registers a signed-in person. A new person sees nothing until the administrator grants it."""
    with LOCK:
        book, uid = people(), str(user["id"])
        entry = book["people"].setdefault(uid, {"sites": [], "view": [], "edit": []})
        entry.update(name=user["name"], email=user["email"], seen=int(time.time()))
        # The first administrator is bound to the account number; a later change of e-mail gives nobody this right.
        if not book["admins"] and user["email"].lower() == str(config().get("admin_email", "")).lower():
            book["admins"].append(uid)
        save_people(book)


def rights(uid):
    book = people()
    if uid == OWNER:
        return {"admin": True, "sites": [s["site"] for s in all_sites()], "view": list(GROUPS), "edit": list(GROUPS)}
    entry = book["people"].get(str(uid)) or {}
    if str(uid) in book["admins"]:
        return {"admin": True, "sites": [s["site"] for s in all_sites()], "view": list(GROUPS), "edit": list(GROUPS)}
    names = {s["site"] for s in all_sites()}
    edit = [g for g in entry.get("edit", []) if g in GROUPS]
    view = [g for g in GROUPS if g in entry.get("view", []) or g in edit]
    return {"admin": False, "sites": [s for s in entry.get("sites", []) if s in names], "view": view, "edit": edit}


# ---------------------------------------------------------------- sites
def all_sites():
    return read_json(SITES, {"sites": []}).get("sites", [])


def is_agfo(name):
    return name.startswith("agfo") or name.endswith(".agfo.app")


def scope(user, wanted):
    """Sites of a request. The default is the AGFO sites; the others are opened from the filter."""
    mine = [s for s in all_sites() if s["site"] in user["rights"]["sites"]]
    if not mine or not user["rights"]["view"]:
        raise Refused("Size henüz kayıt yetkisi verilmedi. Yöneticinize haber verin.", 403)
    if wanted == "all":
        return mine
    if wanted:
        hit = [s for s in mine if s["site"] == wanted]
        if not hit:
            raise Refused("Bu site için yetkiniz yok.", 403)
        return hit
    return [s for s in mine if is_agfo(s["site"])] or mine


def marks():
    return read_json(os.path.join(DATA, "marks.json"), {})


def call(site, action, data, user, timeout=15):
    """One signed request to a site. Returns its data or raises Refused with the site's own message."""
    own = marks().get(str(user["id"]), {}).get(site["site"], [])
    r = user["rights"]
    body = json.dumps({"action": action, "data": data or {}, "actor": {
        "name": user["name"], "email": user["email"], "view": r["view"], "edit": r["edit"], "marks": own}}, ensure_ascii=False).encode()
    stamp, nonce = str(int(time.time())), secrets.token_hex(16)
    sign = hmac.new(site["key"].encode(), ("v1\n%s\n%s\n%s" % (stamp, nonce, hashlib.sha256(body).hexdigest())).encode(), hashlib.sha256).hexdigest()
    req = urllib.request.Request(site["url"].rstrip("/") + "/?rest_route=/agfo-nif/v1/remote", body, {
        "Content-Type": "application/json", "User-Agent": "AGFO-Kayitlar/" + VERSION,
        "X-AGFO-Time": stamp, "X-AGFO-Nonce": nonce, "X-AGFO-Sign": sign})
    try:
        with OPENER.open(req, timeout=timeout) as answer:
            raw = answer.read(40 * 1024 * 1024)
    except urllib.error.HTTPError as e:
        try:
            j = json.loads(e.read(65536).decode("utf-8", "replace"))
        except ValueError:
            j = {}
        inner = j.get("data") if isinstance(j.get("data"), dict) else {}
        text = inner.get("message") or j.get("message") or "Site yanıt vermedi (%d)." % e.code
        raise Refused(text, 403 if e.code == 403 else 502 if e.code >= 500 else 400)
    except (OSError, ValueError):
        raise Refused("Siteye ulaşılamadı.", 502)
    try:
        j = json.loads(raw.decode("utf-8"))
        return j["data"]
    except (ValueError, KeyError, TypeError):
        raise Refused("Sitenin yanıtı okunamadı.", 502)


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None  # a signed request is never sent to another address


OPENER = urllib.request.build_opener(NoRedirect, urllib.request.ProxyHandler({}))


def everywhere(sites, work):
    """work(site) on every site at once: ({site: result}, [errors])."""
    jobs = {POOL.submit(work, s): s["site"] for s in sites}
    done, errors = {}, []
    for job in concurrent.futures.as_completed(jobs):
        try:
            done[jobs[job]] = job.result()
        except Refused as e:
            errors.append({"site": jobs[job], "message": e.message})
        except Exception as e:  # one broken site never hides the others
            print("site %s: %s" % (jobs[job], type(e).__name__), file=sys.stderr, flush=True)
            errors.append({"site": jobs[job], "message": "Beklenmeyen yanıt."})
    if not done and errors:
        raise Refused(errors[0]["message"] if len(sites) == 1 else "Hiçbir siteye ulaşılamadı.", 502)
    return done, sorted(errors, key=lambda e: e["site"])


CHOICES = {}


def choices(site, user, fresh=False):
    key = (site["site"], tuple(user["rights"]["view"]))
    with LOCK:
        hit = CHOICES.get(key)
    if hit and not fresh and time.time() - hit[0] < 600:
        return hit[1]
    value = call(site, "info", {}, user)
    with LOCK:
        CHOICES[key] = (time.time(), value)
    return value


def by_number(user, shown):
    """(site, id on the site) of a shown record number, limited to the person's sites."""
    try:
        shown = int(shown)
    except (TypeError, ValueError):
        raise Refused("Kayıt numarası geçersiz.")
    for site in all_sites():
        if site["n"] == shown // UNIT and site["site"] in user["rights"]["sites"]:
            return site, shown % UNIT
    raise Refused("Bu kaydı görüntüleme yetkiniz yok veya kayıt bulunamadı.", 403)


def label_row(site, row):
    row["id"] = site["n"] * UNIT + int(row["id"])
    row["site"] = site["site"]
    return row


def label_record(site, r, user):
    local = int(r["id"])
    label_row(site, r)
    for p in r.get("previous", []):
        p["id"] = site["n"] * UNIT + int(p["id"])
    for f in r.get("files", []):
        if f.get("cv"):
            f["url"] = user.get("files", PREFIX + "/file?id=%d") % r["id"]
        elif not str(f.get("url", "")).startswith(("https://", "http://")):
            f["url"] = ""
    r["local"] = local
    return r


def total(items):
    out = {}
    for counts in items:
        for k, v in (counts or {}).items():
            out[k] = out.get(k, 0) + int(v)
    return out


def text_key(value):
    value = str(value or "").replace("ı", "i").replace("İ", "i").lower()
    return "".join(c for c in unicodedata.normalize("NFD", value) if not unicodedata.combining(c))


PRIORITY = {"critical": 5, "urgent": 4, "high": 3, "medium": 2, "low": 1}


def in_order(rows, sort):
    """The order of the site screen, over several sites. Equal rows: newest first."""
    name, _, way = str(sort or "newest").partition("-")
    rows.sort(key=lambda r: (-r.get("ts", 0), -r["id"]))
    if name == "record":
        rows.sort(key=lambda r: r.get("ts", 0), reverse=way != "asc")
    elif name in ("sla", "followup"):
        field = "slaTs" if name == "sla" else "nextTs"
        rows.sort(key=lambda r: r.get(field, 0), reverse=way != "asc")
        rows.sort(key=lambda r: not r.get(field))
    elif name == "priority":
        rows.sort(key=lambda r: PRIORITY.get(r.get("priority"), 0), reverse=way != "asc")
    elif name in ("applicant", "title", "type", "status", "owner"):
        field = {"applicant": "name", "title": "title", "type": "type", "status": "status", "owner": "owner"}[name]
        rows.sort(key=lambda r: text_key(r.get(field)), reverse=way != "asc")
        if name == "owner":
            rows.sort(key=lambda r: not r.get("owner"))
        if name == "status":
            rows.sort(key=lambda r: bool(r.get("closed")))
    return rows


# ---------------------------------------------------------------- actions
def text(data, key, limit=20000):
    value = data.get(key, "")
    return str(value)[:limit] if isinstance(value, (str, int, float)) and not isinstance(value, bool) else ""


def query(data):
    return {k: text(data, k, 200) for k in ("view", "record_type", "status", "s", "sort")}


def do_boot(user, data):
    mine = [s for s in all_sites() if s["site"] in user["rights"]["sites"]]
    out = {"version": VERSION, "me": {"name": user["name"], "email": user["email"], "admin": user["rights"]["admin"]},
           "sites": [{"site": s["site"], "agfo": is_agfo(s["site"])} for s in mine], "choices": {}, "errors": []}
    if mine and user["rights"]["view"]:
        done, out["errors"] = everywhere(mine, lambda s: choices(s, user, bool(data.get("fresh"))))
        out["choices"] = done
        base = next((done[s["site"]] for s in mine if s["site"] in done), None)
        out["views"], out["sorts"], out["columns"] = base["views"], base["sorts"], base["columns"]
        for key in ("types", "statuses", "priorities", "services", "reasons"):
            seen, merged = set(), []
            for s in mine:
                for pair in (done.get(s["site"]) or {}).get(key, []):
                    if pair[0] not in seen:
                        seen.add(pair[0])
                        merged.append(pair)
            out[key] = merged
        names = sorted({u[1] for c in done.values() for u in c["users"]}, key=text_key)
        out["users"] = [[n, n] for n in names]
    return out


def do_list(user, data):
    sites, q = scope(user, text(data, "site", 100)), query(data)
    offset = max(0, min(MAX_ROWS - PAGE, int(text(data, "offset", 6) or 0)))
    if data.get("board"):
        done, errors = everywhere(sites, lambda s: call(s, "list", dict(q, board=1, limit=PAGE), user))
        columns = {}
        for s in sites:
            for key, col in (done.get(s["site"]) or {}).get("columns", {}).items():
                box = columns.setdefault(key, {"total": 0, "rows": []})
                box["total"] += col["total"]
                box["rows"] += [label_row(s, r) for r in col["rows"]]
        for box in columns.values():
            box["rows"] = in_order(box["rows"], q["sort"])[:PAGE]
        return {"columns": columns, "counts": total(d["counts"] for d in done.values()), "errors": errors}

    need = offset + PAGE

    def first_rows(site):
        got = call(site, "list", dict(q, limit=min(100, need), offset=0), user)
        while len(got["rows"]) < min(need, got["total"]):
            more = call(site, "list", dict(q, limit=100, offset=len(got["rows"])), user)
            if not more["rows"]:
                break
            got["rows"] += more["rows"]
        return got

    done, errors = everywhere(sites, first_rows)
    rows = [label_row(s, r) for s in sites if s["site"] in done for r in done[s["site"]]["rows"][:need]]
    amount = sum(d["total"] for d in done.values())
    return {"rows": in_order(rows, q["sort"])[offset:need], "total": min(amount, MAX_ROWS), "all": amount,
            "counts": total(d["counts"] for d in done.values()), "errors": errors}


def do_record(user, data):
    site, rid = by_number(user, data.get("record_id"))
    return label_record(site, call(site, "record", {"record_id": rid}, user), user)


SAVE = ("status", "status_note", "assigned_user_id", "priority", "program", "sla_due_at", "followup_at", "closure_reason", "closure_note", "record_action")
NOTE = ("note_body", "note_visibility", "note_subject", "note_send_email", "note_include_original")


def changed(site, answer, user):
    if answer.get("record"):
        label_record(site, answer["record"], user)
    answer.pop("counts", None)  # these are the counts of one site only
    return answer


def do_save(user, data):
    site, rid = by_number(user, data.get("record_id"))
    return changed(site, call(site, "save", dict({k: text(data, k) for k in SAVE if k in data}, record_id=rid), user, 60), user)


def do_note(user, data):
    site, rid = by_number(user, data.get("record_id"))
    return changed(site, call(site, "note", dict({k: text(data, k) for k in NOTE if k in data}, record_id=rid), user, 90), user)


def do_draft(user, data):
    site, rid = by_number(user, data.get("record_id"))
    return call(site, "draft", {"record_id": rid, "prompt": text(data, "prompt", 4000)}, user, 260)


BULK = ("bulk_action", "bulk_status", "bulk_priority", "bulk_followup_at", "bulk_close_reason", "bulk_note")


def do_bulk(user, data):
    ids = data.get("record_ids") if isinstance(data.get("record_ids"), list) else []
    if not ids or len(ids) > MAX_ROWS:
        raise Refused("Önce kayıt seçin.")
    action = text(data, "bulk_action", 40)
    if action not in ("status", "assign", "priority", "followup", "note", "close", "reopen", "legal_hold_on", "legal_hold_off"):
        raise Refused("Bu işlem buradan yapılamaz.", 403)
    groups = {}
    for shown in ids:
        site, rid = by_number(user, shown)
        groups.setdefault(site["site"], (site, []))[1].append(rid)
    send = {k: text(data, k) for k in BULK if k in data}
    name = text(data, "bulk_assigned_user_id", 200)

    def work(site):
        body = dict(send, record_ids=groups[site["site"]][1])
        if action == "assign":
            hit = [u[0] for u in choices(site, user)["users"] if u[1] == name]
            if not hit:
                raise Refused("%s bu sitede görevli değil." % (name or "Seçilen kişi"))
            body["bulk_assigned_user_id"] = hit[0]
        answer = call(site, "bulk", body, user, 90)
        found = re.search(r"\d+", answer.get("message", "")) if answer.get("level") == "success" else None
        return int(found.group(0)) if found else 0

    done, errors = everywhere([g[0] for g in groups.values()], work)
    amount = sum(done.values())
    message = "%d kayda uygulandı." % amount if amount else "Uygulanacak değişiklik bulunamadı."
    if errors:
        message += " " + " ".join("%s: %s" % (e["site"], e["message"]) for e in errors)
    return {"message": message, "level": "success" if amount and not errors else "warning"}


def do_mark(user, data):
    site, rid = by_number(user, data.get("record_id"))
    call(site, "record", {"record_id": rid}, user)  # only a record the person may open can be marked
    with LOCK:
        book = marks()
        mine = book.setdefault(str(user["id"]), {}).setdefault(site["site"], [])
        on = rid not in mine
        if on:
            mine.append(rid)
        else:
            mine.remove(rid)
        del mine[:-500]
        write_json(os.path.join(DATA, "marks.json"), book)
    return {"mark": on, "message": "Yer imine eklendi." if on else "Yer imi kaldırıldı."}


def do_pulse(user, data):
    last = data.get("last") if isinstance(data.get("last"), dict) else {}
    sites = scope(user, "all")
    shown = {s["site"] for s in scope(user, text(data, "site", 100))}

    def work(site):
        try:
            since = max(0, int(last.get(site["site"], 0)))
        except (TypeError, ValueError):
            since = 0
        return call(site, "pulse", {"since": since}, user)

    done, errors = everywhere(sites, work)
    fresh = [dict(n, id=s["n"] * UNIT + n["id"], site=s["site"], mine=n.get("ownerEmail", "").lower() == user["email"].lower())
             for s in sites if s["site"] in done for n in done[s["site"]]["new"]]
    return {"last": {k: v["last"] for k, v in done.items()}, "new": fresh, "errors": errors,
            "counts": total(v["counts"] for k, v in done.items() if k in shown),
            "open": {k: v["counts"].get("open", 0) for k, v in done.items()}}


def do_report(user, data):
    days = int(text(data, "days", 5) or 90) if text(data, "days", 5).isdigit() or not data.get("days") else 90
    sites = scope(user, text(data, "site", 100))
    done, errors = everywhere(sites, lambda s: call(s, "report", {"days": days}, user, 30))
    figures, charts = [], {}
    for r in done.values():
        for i, (value, label) in enumerate(r["figures"]):
            if i >= len(figures):
                figures.append([0, label])
            figures[i][0] += int(value)
        for title, rows in r["charts"].items():
            box = charts.setdefault(title, {})
            for label, value in rows:
                box[label] = box.get(label, 0) + int(value)
    answered = sum(r["answered"] for r in done.values())
    merged = {t: sorted(([k, v] for k, v in box.items()), key=lambda x: -x[1])[:12] for t, box in charts.items()}
    if len(done) > 1:
        merged = dict([("Siteye göre", sorted(([k, r["figures"][0][0]] for k, r in done.items()), key=lambda x: -x[1]))], **merged)
    return {"figures": figures, "charts": merged, "hours": sum(r["answer_seconds"] for r in done.values()) / answered / 3600 if answered else None, "errors": errors}


def do_forms(user, data):
    sites = scope(user, text(data, "site", 100))
    done, errors = everywhere(sites, lambda s: call(s, "forms", {}, user))
    rows = [dict(f, site=s["site"], admin=s["url"].rstrip("/") + "/wp-admin/admin.php?page=agfo-native-intake-core-forms") for s in sites if s["site"] in done for f in done[s["site"]]["forms"]]
    return {"forms": rows, "errors": errors}


def need_admin(user):
    if not user["rights"]["admin"]:
        raise Refused("Bu sayfaya erişim yetkiniz yok.", 403)


def do_people(user, data):
    need_admin(user)
    book = people()
    out = [dict({k: p.get(k) for k in ("name", "email", "sites", "view", "edit", "seen")}, id=uid, admin=uid in book["admins"]) for uid, p in book["people"].items()]
    return {"people": sorted(out, key=lambda p: text_key(p["name"])), "sites": [s["site"] for s in all_sites()]}


def do_grant(user, data):
    need_admin(user)
    names = {s["site"] for s in all_sites()}

    def chosen(key, allowed):
        value = data.get(key) if isinstance(data.get(key), list) else []
        return [v for v in value if isinstance(v, str) and v in allowed]

    with LOCK:
        book, uid = people(), text(data, "id", 20)
        if uid not in book["people"]:
            raise Refused("Kişi bulunamadı.")
        edit = chosen("edit", GROUPS)
        book["people"][uid].update(sites=chosen("sites", names), edit=edit, view=[g for g in GROUPS if g in edit or g in chosen("view", GROUPS)])
        make = bool(data.get("admin"))
        if make and uid not in book["admins"]:
            book["admins"].append(uid)
        elif not make and uid in book["admins"]:
            if uid == str(user["id"]):
                raise Refused("Kendi yöneticiliğinizi kaldıramazsınız.")
            book["admins"].remove(uid)
        save_people(book)
    print("grant by %s: person %s" % (user["id"], uid), flush=True)
    return dict(do_people(user, {}), message="Yetkiler kaydedildi.")


ACTIONS = {"boot": do_boot, "list": do_list, "record": do_record, "save": do_save, "note": do_note, "draft": do_draft, "bulk": do_bulk,
           "mark": do_mark, "pulse": do_pulse, "report": do_report, "forms": do_forms, "people": do_people, "grant": do_grant}


# ---------------------------------------------------------------- sign-in
def board(method, path, token=None, body=None):
    req = urllib.request.Request(config().get("pano_api", "http://127.0.0.1:18145") + "/api/v1" + path, json.dumps(body).encode() if body is not None else None,
                                 {"Content-Type": "application/json"}, method=method)
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with OPENER.open(req, timeout=15) as r:
            return r.status, json.loads(r.read(1024 * 1024).decode("utf-8"))
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read(65536).decode("utf-8", "replace"))
        except ValueError:
            return e.code, {}
    except (OSError, ValueError):
        raise Refused("Pano'ya ulaşılamadı, giriş yapılamıyor.", 502)


TRIES = {}


def locked(key):
    with LOCK:
        now = time.time()
        TRIES[key] = [t for t in TRIES.get(key, []) if now - t < 900]
        if not TRIES[key]:
            del TRIES[key]
            return False
        return len(TRIES[key]) >= 6


def missed(*keys):
    with LOCK:
        for k in keys:
            TRIES.setdefault(k, []).append(time.time())


def sign_in(data, ip):
    token, name = text(data, "token", 4000), text(data, "user", 200).strip()
    keys = ["ip:" + ip] + (["user:" + name.lower()] if name else [])
    if any(locked(k) for k in keys):
        raise Refused("Çok fazla hatalı deneme. 15 dakika sonra yeniden deneyin.", 429)
    if text(data, "key", 200):
        own = str(config().get("menu_key", ""))
        if len(own) < 40 or not hmac.compare_digest(own.encode(), text(data, "key", 200).encode()):
            missed(keys[0])
            raise Refused("Menü bağlantısı geçersiz. Domain Center'dan yeniden açın.", 401)
        print("menu sign-in from %s" % ip, flush=True)
        return {"id": OWNER, "name": OWNER_NAME, "email": str(config().get("admin_email", "")), "menu": hashlib.sha256(own.encode()).hexdigest()}
    if not token:
        body = {"username": name, "password": text(data, "password", 1000), "long_token": False}
        if text(data, "code", 10):
            body["totp_passcode"] = text(data, "code", 10)
        status, r = board("POST", "/login", body=body)
        if status != 200 or not r.get("token"):
            if r.get("code") == 1017:
                raise Refused("Doğrulama kodu gerekli.", 412)
            missed(*keys)
            raise Refused("Kullanıcı adı ya da şifre hatalı.", 401)
        token = r["token"]
    status, me = board("GET", "/user", token=token)
    if status != 200 or not me.get("id"):
        missed(keys[0])
        raise Refused("Oturum geçersiz.", 401)
    user = {"id": int(me["id"]), "name": str(me.get("name") or me.get("username") or "").strip()[:120], "email": str(me.get("email") or "").strip()}
    if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", user["email"]) or not user["name"]:
        raise Refused("Pano hesabınızda ad ya da e-posta eksik.", 403)
    known(user)
    return user


def sessions():
    return read_json(os.path.join(DATA, "sessions.json"), {})


def open_session(user):
    sid = secrets.token_urlsafe(32)
    with LOCK:
        book = {k: v for k, v in sessions().items() if v["until"] > time.time()}
        book[hashlib.sha256(sid.encode()).hexdigest()] = dict(user, until=time.time() + SESSION_TTL)
        write_json(os.path.join(DATA, "sessions.json"), book)
    return sid


# ---------------------------------------------------------------- http
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
CSP = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; form-action 'self'; base-uri 'none'; frame-ancestors 'self' https://agfo.net.tr"


class Handler(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "AGFO-Kayitlar", "", "HTTP/1.1"
    timeout = 330

    def log_message(self, *a):
        pass

    def ip(self):
        return (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip() or self.client_address[0]

    def answer(self, status, body, kind, extra=()):
        self.send_response(status)
        for k, v in (("Content-Type", kind), ("Content-Length", str(len(body))), ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", CSP)) + (() if any(k == "Cache-Control" for k, _ in extra) else (("Cache-Control", "no-store"),)) + tuple(extra):
            self.send_header(k, v)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def reply(self, status, data, extra=()):
        self.answer(status, json.dumps({"success": status == 200, "data": data}, ensure_ascii=False).encode(), "application/json; charset=utf-8", extra)

    def sid(self):
        for part in self.headers.get("Cookie", "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == "agfo_kayitlar":
                return hashlib.sha256(v.encode()).hexdigest()
        return ""

    def user(self):
        token = self.headers.get("Authorization", "")
        if token.startswith("Bearer "):  # AGFO Panel on this server, for its signed-in administrator
            own = str(config().get("panel_key", ""))
            if len(own) < 40 or not hmac.compare_digest(own.encode(), token[7:].encode()):
                raise Refused("Panel anahtarı geçersiz.", 403)
            return {"id": OWNER, "name": OWNER_NAME, "email": str(config().get("admin_email", "")), "rights": rights(OWNER), "files": "/admin/kayitlar/dosya?id=%d"}
        s = sessions().get(self.sid())
        if not s or s["until"] < time.time():
            raise Refused("Oturum süresi doldu.", 401)
        if s["id"] == OWNER and s.get("menu") != hashlib.sha256(str(config().get("menu_key", "")).encode()).hexdigest():
            raise Refused("Oturum süresi doldu.", 401)  # a renewed key ends the sessions opened with the old one
        return {"id": s["id"], "name": s["name"], "email": s["email"], "rights": rights(s["id"])}

    def cookie(self, value, age):
        return (("Set-Cookie", "agfo_kayitlar=%s; Path=%s; Max-Age=%d; Secure; HttpOnly; SameSite=Strict" % (value, PREFIX, age)),)

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        parts = urlsplit(self.path)
        path = parts.path[len(PREFIX):] if parts.path.startswith(PREFIX) else parts.path
        try:
            if path == "/saglik":
                return self.answer(200, b"ok", "text/plain")
            if path == "/file":
                return self.file(parse_qs(parts.query).get("id", [""])[0])
            if path == "":
                self.send_response(302)
                self.send_header("Location", PREFIX + "/")
                self.send_header("Content-Length", "0")
                return self.end_headers()
            name = "index.html" if path == "/" else path[len("/static/"):] if path.startswith("/static/") else ""
            if not re.match(r"^[a-z0-9-]+\.(html|css|js|svg)$", name) or not os.path.isfile(os.path.join(HERE, "static", name)):
                return self.answer(404, "Sayfa bulunamadı".encode(), "text/plain; charset=utf-8")
            with open(os.path.join(HERE, "static", name), "rb") as f:
                body = f.read()
            if name == "index.html":
                body = body.replace(b"@V@", VERSION.encode())
            self.answer(200, body, TYPES[os.path.splitext(name)[1]], (("Cache-Control", "public, max-age=86400"),) if name != "index.html" and "v=" in parts.query else ())
        except Refused as e:
            self.answer(e.status, e.message.encode(), "text/plain; charset=utf-8")

    def file(self, shown):
        user = self.user()
        site, rid = by_number(user, shown)
        f = call(site, "file", {"record_id": rid}, user, 60)
        name = re.sub(r"[^\w. -]", "_", str(f.get("name") or "cv"))[:120]
        self.answer(200, base64.b64decode(f["base64"]), "application/octet-stream", (("Content-Disposition", "attachment; filename=\"cv%s\"; filename*=UTF-8''%s" % (os.path.splitext(name)[1] if name.isascii() else "", quote(name))),))

    def do_POST(self):
        path = urlsplit(self.path).path
        action = path[len(PREFIX + "/api/"):] if path.startswith(PREFIX + "/api/") else ""
        try:
            size = int(self.headers.get("Content-Length") or 0)
            if size > 1024 * 1024:
                self.close_connection = True
                raise Refused("İstek çok büyük.", 413)
            raw = self.rfile.read(size)
            origin = self.headers.get("Origin", "")
            if self.headers.get("X-AGFO") != "1" or (origin and urlsplit(origin).netloc != self.headers.get("Host", "")):
                raise Refused("İstek reddedildi.", 403)
            try:
                data = json.loads(raw.decode("utf-8") or "{}")
            except ValueError:
                raise Refused("İstek okunamadı.")
            if not isinstance(data, dict):
                raise Refused("İstek okunamadı.")
            if action == "login":
                user = sign_in(data, self.ip())
                return self.reply(200, {"name": user["name"]}, self.cookie(open_session(user), SESSION_TTL))
            if action == "logout":
                with LOCK:
                    book = sessions()
                    if book.pop(self.sid(), None):
                        write_json(os.path.join(DATA, "sessions.json"), book)
                return self.reply(200, {}, self.cookie("", 0))
            if action not in ACTIONS:
                raise Refused("İşlem bulunamadı.", 404)
            self.reply(200, ACTIONS[action](self.user(), data))
        except Refused as e:
            self.reply(e.status, {"message": e.message})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as e:
            print("%s: %r" % (action, e), file=sys.stderr, flush=True)
            self.reply(500, {"message": "İşlem tamamlanamadı."})


def main():
    server = ThreadingHTTPServer(("127.0.0.1", int(config().get("port", 18150))), Handler)
    server.daemon_threads = True
    server.serve_forever()


if __name__ == "__main__":
    main()
