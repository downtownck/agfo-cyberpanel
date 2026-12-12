#!/usr/bin/env python3
# AGFO Isler: Vikunja arayuzunun ad ve logo metinlerini AGFO markasina cevirir.
# Vikunja'nin sundugu dosyalari (index.html, /assets/*.js, manifest) indirir, metinleri sirali
# degistirir ve degisen dosyalari nginx'in sundugu klasore yazar. Surum sabit oldugu icin dosyalar
# kurulumda bir kez uretilir. Kullanim: brand.py <vikunja-adresi> <cikis-klasoru>
import os, re, shutil, sys, urllib.request

BASE, OUT = sys.argv[1].rstrip("/"), sys.argv[2]
SRC = "https://github.com/go-vikunja/vikunja/tree/v2.8.0"   # AGPL: kaynak kod baglantisi korunur

# sira onemli: once uzun/ekli bicimler, en son yalin ad
REPL = [
    ("Powered by Vikunja", "Kaynak kod"),
    ("Vikunja altyapısıyla çalışır", "Kaynak kod"),
    ("https://vikunja.io/?utm_source=powered_by", SRC),
    ("window.CUSTOM_LOGO_URL = ''", "window.CUSTOM_LOGO_URL = '/agfo/logo.svg'"),
    ("window.CUSTOM_LOGO_URL_DARK = ''", "window.CUSTOM_LOGO_URL_DARK = '/agfo/logo-dark.svg'"),
    ("Vikunja (/vɪˈkuːnjə/) - The to-do app to organize your life.", "AGFO iş takibi"),
    ("Vikunja's Logo", "AGFO İşler"),
    ("Vikunja'dan", "AGFO İşler'den"),
    ("Vikunja'daki", "AGFO İşler'deki"),
    ("Vikunja'da", "AGFO İşler'de"),
    ("Vikunja'ya", "AGFO İşler'e"),
    ("Vikunja'yı", "AGFO İşler'i"),
    ("Vikunja'nın", "AGFO İşler'in"),
    ("Vikunja'nin", "AGFO İşler'in"),
    ("Vikunja", "AGFO İşler"),
    ('content="#1973ff"', 'content="#ff3d7f"'),
]
HTML_REPL = [("</head>", '<link rel="stylesheet" href="/agfo/agfo.css"><script src="/agfo/agfo.js" defer></script></head>')]


def get(path):
    with urllib.request.urlopen(BASE + path, timeout=20) as r:
        return r.read(), r.headers.get_content_type()


def main():
    tmp = OUT + ".yeni"
    shutil.rmtree(tmp, ignore_errors=True)
    os.makedirs(tmp)
    seen, queue, changed = set(), ["/", "/index.html", "/site.webmanifest", "/manifest.webmanifest", "/sw.js"], 0
    while queue:
        p = queue.pop()
        if p in seen:
            continue
        seen.add(p)
        try:
            body, ctype = get(p)
        except Exception:
            continue
        if not (p.endswith((".js", ".html", ".webmanifest", ".json")) or ctype in ("text/html", "application/javascript", "text/javascript")):
            continue
        t = body.decode("utf-8", "replace")
        # tembel yuklenen parcalar dahil tum js dosyalarini bul
        for m in re.findall(r"assets/([A-Za-z0-9_.@-]+\.js)", t):
            queue.append("/assets/" + m)
        for m in re.findall(r"[\"'`]\./([A-Za-z0-9_.@-]+\.js)[\"'`]", t):
            queue.append("/assets/" + m)
        n = t
        for a, b in REPL + (HTML_REPL if (p == "/" or p.endswith(".html")) else []):
            n = n.replace(a, b)
        if n != t:
            dst = os.path.join(tmp, p.lstrip("/") or "index.html")
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            with open(dst, "w", encoding="utf-8") as f:
                f.write(n)
            changed += 1
    for root, dirs, files in os.walk(tmp):
        os.chmod(root, 0o755)
        for f in files:
            os.chmod(os.path.join(root, f), 0o644)
    shutil.rmtree(OUT, ignore_errors=True)
    os.replace(tmp, OUT)
    print("%d dosya tarandi, %d dosya markalandi" % (len(seen), changed))
    return 0 if changed else 1


if __name__ == "__main__":
    sys.exit(main())
