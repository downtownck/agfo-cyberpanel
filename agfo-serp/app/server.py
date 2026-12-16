# -*- coding: utf-8 -*-
"""AGFO SERP: Google results as a person in this server's country sees them.

Runs on the agspain server (Spain). Listens only on the Tailscale address. CMX Plus asks
GET /search?q=...&hl=es&gl=es&host=www.google.es&start=0 with header X-AGFO-Key and gets
{"status": "ok|blocked|consent|error", "urls": [...]} - organic result URLs in order.

A headless Chromium (Playwright) is started per request and closed afterwards, so the
server keeps its memory between requests. One request at a time.
"""
import json
import os
import re
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

CONFIG = os.environ.get("AGFO_SERP_CONFIG", "/opt/agfo-serp/config/config.json")
HOST_RE = re.compile(r"^www\.google\.[a-z.]{2,12}$")
LANG_RE = re.compile(r"^[a-z]{2}$")
CHROME_UA = ("Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) "
             "Chrome/131.0.0.0 Safari/537.36")
SOCS = "CAESEwgDEgk0ODE3Nzk3MjQaAmVuIAEaBgiA_LyaBg"
JS_LINKS = """() => {
  const out = [];
  const root = document.querySelector('#rso') || document.querySelector('#search') || document.body;
  root.querySelectorAll('a h3').forEach(h => {
    const a = h.closest('a');
    if (a && a.href && a.href.startsWith('http')) out.push(a.href);
  });
  return out;
}"""
CONSENT_BUTTONS = ['button:has-text("Aceptar todo")', 'button:has-text("Accept all")',
                   'button:has-text("Tümünü kabul et")', 'form[action*="consent"] button']


def load_config():
    with open(CONFIG, encoding="utf-8") as fh:
        return json.load(fh)


def search(q, hl, gl, host, start, timeout_ms=30000):
    from playwright.sync_api import sync_playwright

    url = "https://%s/search?%s" % (host, urlencode({"q": q, "hl": hl, "gl": gl, "start": start, "pws": 0}))
    domain = "." + host.split("www.", 1)[-1]
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True, args=["--no-sandbox", "--disable-dev-shm-usage",
                                                         "--disable-gpu", "--blink-settings=imagesEnabled=false"])
        try:
            ctx = browser.new_context(locale="%s-%s" % (hl, gl.upper()), user_agent=CHROME_UA,
                                      timezone_id="Europe/Madrid" if gl == "es" else None,
                                      viewport={"width": 1280, "height": 900})
            ctx.add_cookies([{"name": "SOCS", "value": SOCS, "domain": domain, "path": "/"},
                             {"name": "CONSENT", "value": "YES+", "domain": domain, "path": "/"}])
            page = ctx.new_page()
            page.route(re.compile(r".*\.(png|jpg|jpeg|gif|webp|svg|woff2?|ttf)(\?.*)?$"), lambda r: r.abort())
            page.goto(url, wait_until="domcontentloaded", timeout=timeout_ms)
            if "consent." in page.url:
                for sel in CONSENT_BUTTONS:
                    try:
                        page.click(sel, timeout=3000)
                        page.wait_for_load_state("domcontentloaded", timeout=timeout_ms)
                        break
                    except Exception:
                        continue
            if "/sorry/" in page.url or page.query_selector("form#captcha-form, #recaptcha"):
                return {"status": "blocked", "urls": []}
            if "consent." in page.url:
                return {"status": "consent", "urls": []}
            try:
                page.wait_for_selector("#search, #rso, #botstuff", timeout=10000)
            except Exception:
                pass
            urls = page.evaluate(JS_LINKS)
        finally:
            browser.close()
    out, seen = [], set()
    for u in urls:
        h = (urlsplit(u).hostname or "").lower()
        if not h or re.search(r"(^|\.)(google\.[a-z.]+|gstatic\.com|googleusercontent\.com)$", h):
            continue
        k = u.split("#", 1)[0]
        if k in seen:
            continue
        seen.add(k)
        out.append(u)
    return {"status": "ok", "urls": out}


class Handler(BaseHTTPRequestHandler):
    server_version = "AGFO-SERP/1.0"

    def log_message(self, fmt, *args):
        sys.stderr.write("%s %s\n" % (self.client_address[0], fmt % args))

    def reply(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        cfg = self.server.cfg
        parts = urlsplit(self.path)
        if parts.path == "/healthz":
            return self.reply(200, {"ok": True})
        if self.headers.get("X-AGFO-Key", "") != cfg["key"]:
            return self.reply(403, {"status": "error", "error": "key"})
        if parts.path != "/search":
            return self.reply(404, {"status": "error", "error": "not_found"})
        qs = parse_qs(parts.query)
        q = (qs.get("q") or [""])[0].strip()
        hl = (qs.get("hl") or ["es"])[0]
        gl = (qs.get("gl") or ["es"])[0]
        host = (qs.get("host") or ["www.google.es"])[0]
        try:
            start = max(0, min(90, int((qs.get("start") or ["0"])[0])))
        except ValueError:
            start = 0
        if not q or len(q) > 120 or not LANG_RE.match(hl) or not LANG_RE.match(gl) or not HOST_RE.match(host):
            return self.reply(400, {"status": "error", "error": "params"})
        t0 = time.time()
        try:
            res = search(q, hl, gl, host, start)
        except Exception as exc:  # browser or network failure
            res = {"status": "error", "urls": [], "error": type(exc).__name__}
        res["ms"] = int((time.time() - t0) * 1000)
        return self.reply(200, res)


def main():
    cfg = load_config()
    srv = HTTPServer((cfg["bind"], int(cfg.get("port", 8890))), Handler)
    srv.cfg = cfg
    srv.serve_forever()


if __name__ == "__main__":
    main()
