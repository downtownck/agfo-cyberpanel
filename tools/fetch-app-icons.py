"""One-off: fetch each catalog app's own icon from its homepage (apple-touch-icon / icon links / favicon), else GitHub avatar.
Writes /root/app-icons/<id>.<ext> and index.json. Read-only towards the sites."""
import glob, json, os, re, ssl, sys, urllib.request
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

CAT = sys.argv[1] if len(sys.argv) > 1 else "/opt/agfo-app-store/app/catalog"
OUT = "/root/app-icons"
UA = {"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/124 Safari/537.36"}
os.makedirs(OUT, exist_ok=True)
ctx = ssl.create_default_context()


def get(url, limit=400000):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=12, context=ctx) as r:
        return r.geturl(), r.headers.get("Content-Type", ""), r.read(limit + 1)


class Links(HTMLParser):
    def __init__(self):
        HTMLParser.__init__(self)
        self.found = []

    def handle_starttag(self, tag, attrs):
        a = dict((k.lower(), v or "") for k, v in attrs)
        if tag == "link" and "icon" in a.get("rel", "").lower() and a.get("href"):
            self.found.append((a["rel"].lower(), a.get("sizes", ""), a.get("type", ""), a["href"]))
        if tag == "meta" and a.get("property", "").lower() in ("og:logo",) and a.get("content"):
            self.found.append(("og", "", "", a["content"]))


def kind(data, ctype):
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
    head = data[:2000].lower()
    if b"<svg" in head and b"<html" not in head:
        return "svg"
    return ""


def score(rel, sizes, typ, href):
    s = 0
    if href.lower().endswith(".svg") or "svg" in typ:
        s += 300
    if "apple-touch" in rel:
        s += 200
    m = re.findall(r"(\d+)x\d+", sizes or "")
    if m:
        s += min(max(int(x) for x in m), 256)
    if href.lower().endswith(".ico"):
        s -= 100
    return s


index = {}
for f in sorted(glob.glob(CAT + "/*.json")):
    d = json.load(open(f))
    app, home = d["id"], d.get("homepage", "")
    cands = []
    try:
        final, ctype, html = get(home)
        p = Links()
        p.feed(html.decode("utf-8", "replace"))
        for rel, sizes, typ, href in p.found:
            cands.append((score(rel, sizes, typ, href), urljoin(final, href)))
        base = "{0.scheme}://{0.netloc}".format(urlparse(final))
    except Exception as exc:
        base = "{0.scheme}://{0.netloc}".format(urlparse(home))
        print(app, "homepage error", exc)
    cands.sort(key=lambda x: -x[0])
    urls = [u for _, u in cands] + [base + "/apple-touch-icon.png", base + "/favicon.svg", base + "/favicon.ico"]
    gh = re.match(r"https://(?:github\.com|raw\.githubusercontent\.com)/([^/]+)/", (d.get("download") or {}).get("url", ""))
    if gh:
        urls.append("https://github.com/%s.png?size=128" % gh.group(1))
    got = None
    for u in urls:
        try:
            _, ctype, data = get(u)
        except Exception:
            continue
        if len(data) > 400000 or len(data) < 100:
            continue
        k = kind(data, ctype)
        if k:
            got = (u, k, data)
            break
    if not got:
        print(app, "NONE")
        continue
    u, k, data = got
    for old in glob.glob(OUT + "/%s.*" % app):
        os.remove(old)
    open(os.path.join(OUT, "%s.%s" % (app, k)), "wb").write(data)
    index[app] = {"file": "%s.%s" % (app, k), "source": u, "bytes": len(data)}
    print(app, k, len(data), u)
json.dump(index, open(os.path.join(OUT, "index.json"), "w"), indent=1)
print("TOTAL", len(index))
