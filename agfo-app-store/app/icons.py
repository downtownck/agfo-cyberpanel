"""Catalog app icons: downloaded once from each app's own website and cached under config/icons.

Order per app: the homepage's own icon links (SVG > apple-touch-icon > largest PNG), then /apple-touch-icon.png,
/favicon.svg, /favicon.ico, then the project's GitHub organisation avatar. Only real image files are kept
(checked by their first bytes), at most 200 KB each. Python 3.8, standard library only.
"""
import glob
import json
import os
import re
import ssl
import threading
import time
import urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import catalog
import store

ICON_DIR = os.path.join(store.CONFIG_DIR, "icons")
INDEX = os.path.join(ICON_DIR, "index.json")
SCHEME_FILE = os.path.join(ICON_DIR, "scheme")
SCHEME = "2"
MAX = 200 * 1024
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124 Safari/537.36"}
MIME = {"png": "image/png", "jpg": "image/jpeg", "gif": "image/gif", "webp": "image/webp", "ico": "image/x-icon",
        "svg": "image/svg+xml"}
# sitesi ikon vermeyen projeler için resmi GitHub kuruluşu
FALLBACK = {"dokuwiki": "https://github.com/dokuwiki.png?size=128", "phpbb": "https://github.com/phpbb.png?size=128",
            "drupal": "https://github.com/drupal.png?size=128"}
ID_RE = re.compile(r"^[a-z0-9_-]{1,64}$")
_STATE = {"running": False, "started": 0, "done": 0, "total": 0, "error": ""}
_LOCK = threading.Lock()


class _Links(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self)
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict((k.lower(), v or "") for k, v in attrs)
        if tag == "link" and "icon" in a.get("rel", "").lower() and a.get("href"):
            self.found.append((a["rel"].lower(), a.get("sizes", ""), a.get("type", ""), a["href"]))


def _get(url, limit):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=12, context=ssl.create_default_context()) as r:
        return r.geturl(), r.read(limit + 1)


def _kind(data):
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "png"
    if data[:3] == b"\xff\xd8\xff":
        return "jpg"
    if data[:4] == b"GIF8":
        return "gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp"
    if data[:4] == b"\x00\x00\x01\x00":
        return "ico"
    head = data[:3000].lower()
    if b"<svg" in head and b"<html" not in head:
        return "svg"
    return ""


def _score(rel, sizes, typ, href):
    s = 0
    if href.lower().split("?")[0].endswith(".svg") or "svg" in typ:
        s += 300
    if "apple-touch" in rel:
        s += 200
    m = re.findall(r"(\d+)x\d+", sizes or "")
    if m:
        s += min(max(int(x) for x in m), 256)
    if href.lower().split("?")[0].endswith(".ico"):
        s -= 100
    return s


DASH = "https://cdn.jsdelivr.net/gh/homarr-labs/dashboard-icons/%s/%s.%s"
# uygulamanın resmi GitHub kuruluşu (kişisel hesaplar değil); site ikonu küçükse buradan alınır
GH_ORG = {"mybb": "mybb", "opencart": "opencart", "omeka": "omeka", "concrete": "concretecms", "espocrm": "espocrm",
          "invoiceplane": "InvoicePlane", "nextcloud": "nextcloud", "suitecrm": "salesagility", "shaarli": "shaarli",
          "moodle": "moodle", "roundcube": "roundcube", "phpmyadmin": "phpmyadmin", "limesurvey": "LimeSurvey",
          "gibbon": "GibbonEdu", "akaunting": "akaunting", "piwigo": "Piwigo", "matomo": "matomo-org",
          "mautic": "mautic", "joomla": "joomla", "drupal": "drupal", "wordpress": "WordPress", "osticket": "osTicket",
          "mediawiki": "wikimedia", "chamilo": "chamilo", "humhub": "humhub", "friendica": "friendica",
          "prestashop": "PrestaShop", "thirtybees": "thirtybees", "typemill": "typemill", "wondercms": "WonderCMS",
          "leantime": "Leantime", "invoiceninja": "invoiceninja", "revive": "revive-adserver", "backdrop": "backdrop",
          "textpattern": "textpattern", "serendipity": "s9y", "zenphoto": "zenphoto", "phplist": "phpList",
          "qloapps": "Qloapps", "abantecart": "abantecart", "dokuwiki": "dokuwiki", "phpbb": "phpbb", "lychee": "LycheeOrg",
          "freshrss": "FreshRSS", "kanboard": "kanboard", "freescout": "freescout-help-desk", "filegator": "filegator",
          "yourls": "YOURLS", "grav": "getgrav", "expressionengine": "ExpressionEngine", "dolibarr": "Dolibarr",
          "processwire": "processwire", "xoops": "XOOPS", "e107": "e107inc", "bludit": "bludit", "zencart": "zencart",
          "woocommerce": "woocommerce", "adminer": "vrana", "dotclear": "dotclear", "pmwiki": "pmwiki"}
GOOD = 96


def _pixels(data, kind):
    """Rough icon edge in pixels (0 = unknown). SVG counts as large."""
    try:
        if kind == "svg":
            return 1024
        if kind == "png" and len(data) > 24:
            return min(int.from_bytes(data[16:20], "big"), int.from_bytes(data[20:24], "big"))
        if kind == "ico" and len(data) > 6:
            n, best = int.from_bytes(data[4:6], "little"), 0
            for i in range(min(n, 20)):
                w = data[6 + 16 * i] or 256
                best = max(best, w)
            return best
        if kind == "gif" and len(data) > 10:
            return min(int.from_bytes(data[6:8], "little"), int.from_bytes(data[8:10], "little"))
        if kind in ("webp", "jpg"):
            return GOOD
    except Exception:
        pass
    return 0


def _candidates(entry):
    home = entry.get("homepage", "")
    slug = re.sub(r"[^a-z0-9]+", "-", entry.get("name", "").lower()).strip("-")
    urls = []
    for name in dict.fromkeys([entry["id"], slug]):
        urls += [DASH % ("svg", name, "svg"), DASH % ("png", name, "png")]
    base = ""
    if home:
        try:
            final, html = _get(home, 600000)
            p = _Links()
            p.feed(html.decode("utf-8", "replace"))
            urls = [urljoin(final, h) for _, h in sorted(((_score(r, s, t, h), h) for r, s, t, h in p.found), key=lambda x: -x[0])]
            base = "{0.scheme}://{0.netloc}".format(urlparse(final))
        except Exception:
            base = "{0.scheme}://{0.netloc}".format(urlparse(home))
    if base:
        urls += [base + "/apple-touch-icon.png", base + "/favicon.svg", base + "/favicon.ico"]
    if entry["id"] in GH_ORG:
        urls.append("https://github.com/%s.png?size=160" % GH_ORG[entry["id"]])
    if entry["id"] in FALLBACK:
        urls.append(FALLBACK[entry["id"]])
    gh = re.match(r"https://(?:github\.com|raw\.githubusercontent\.com)/([^/]+)/", (entry.get("download") or {}).get("url", ""))
    if gh:
        urls.append("https://github.com/%s.png?size=128" % gh.group(1))
    return [u for u in urls if u.startswith("https://")]


def _clean_svg(data):
    """Drop scripts, event handlers and external references; the icon is shown as an image anyway."""
    t = data.decode("utf-8", "replace")
    t = re.sub(r"(?is)<script.*?</script>", "", t)
    t = re.sub(r"(?is)<foreignObject.*?</foreignObject>", "", t)
    t = re.sub(r"(?i)\son[a-z]+\s*=\s*(\"[^\"]*\"|'[^']*')", "", t)
    t = re.sub(r"(?i)(href\s*=\s*[\"'])\s*(javascript:|https?:)[^\"']*", r"\1#", t)
    return t.encode("utf-8")


def load_index():
    try:
        with open(INDEX, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _fetch_one(entry):
    best = None                          # (pixels, url, kind, data)
    for url in _candidates(entry):
        try:
            _, data = _get(url, MAX)
        except Exception:
            continue
        if len(data) > MAX or len(data) < 64:
            continue
        k = _kind(data)
        if not k:
            continue
        px = _pixels(data, k)
        if best is None or px > best[0]:
            best = (px, url, k, data)
        if px >= GOOD:
            break
    if best:
        _, url, k, data = best
        if k == "svg":
            data = _clean_svg(data)
        for old in glob.glob(os.path.join(ICON_DIR, entry["id"] + ".*")):
            os.remove(old)
        name = "%s.%s" % (entry["id"], k)
        with open(os.path.join(ICON_DIR, name), "wb") as fh:
            fh.write(data)
        return {"file": name, "source": url, "bytes": len(data), "time": int(time.time()), "px": best[0]}
    return None


def refresh(force=False, only=None):
    """Download missing icons (or all with force). Runs in a background thread; see status()."""
    with _LOCK:
        if _STATE["running"]:
            return status()
        _STATE.update(running=True, started=int(time.time()), done=0, error="")

    def work():
        try:
            os.makedirs(ICON_DIR, mode=0o755, exist_ok=True)
            idx = load_index()
            apps = [a for a in catalog.load() if (not only or a["id"] in only)]
            _STATE["total"] = len(apps)
            for a in apps:
                have = idx.get(a["id"])
                if force or not have or not os.path.isfile(os.path.join(ICON_DIR, have.get("file", ""))):
                    got = _fetch_one(a)
                    if got:
                        idx[a["id"]] = got
                _STATE["done"] += 1
            if force:
                with open(SCHEME_FILE, "w") as fh:
                    fh.write(SCHEME)
            tmp = INDEX + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(idx, fh, indent=1)
            os.replace(tmp, INDEX)
            store.audit("icons_refresh", {"count": len(idx), "force": bool(force)})
        except Exception as exc:
            _STATE["error"] = str(exc)[:300]
        finally:
            _STATE["running"] = False
    threading.Thread(target=work, daemon=True).start()
    return status()


def status():
    idx = load_index()
    return {"running": _STATE["running"], "done": _STATE["done"], "total": _STATE["total"], "error": _STATE["error"],
            "count": len(idx), "apps": len(catalog.load()), "version": _version(idx)}


def _version(idx):
    return str(max([v.get("time", 0) for v in idx.values()] or [0]))


def get(app_id):
    """(bytes, mime) of a cached icon, or (None, None)."""
    if not ID_RE.match(app_id or ""):
        return None, None
    e = load_index().get(app_id)
    if not e:
        return None, None
    path = os.path.join(ICON_DIR, os.path.basename(e.get("file", "")))
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX + 1)
    except OSError:
        return None, None
    return data, MIME.get(path.rsplit(".", 1)[-1], "application/octet-stream")


def outdated():
    try:
        return open(SCHEME_FILE).read().strip() != SCHEME
    except OSError:
        return True
