# DomainMOD kurulum sihirbazini otomatik doldurur (AGFO Domains install.sh cagirir).
import os, re, sys, json, secrets, urllib.request, urllib.parse, http.cookiejar
B = "http://127.0.0.1:18098"
cj = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(cj))
pw = sys.argv[1]
want = {"new_language": "en_US.UTF-8", "new_timezone": "Europe/Istanbul", "new_currency": "USD",
        "new_admin_username": "admin", "new_username": "admin", "new_first_name": "Cemal", "new_last_name": "Kara",
        "new_email_address": os.environ.get("DM_ADMIN_EMAIL", "cgkara@gmail.com"), "new_admin_email": os.environ.get("DM_ADMIN_EMAIL", "cgkara@gmail.com"),
        "new_password": pw, "new_password_confirmation": pw, "new_password_confirm": pw, "new_admin_password": pw, "new_admin_password_confirmation": pw, "new_admin_first_name": os.environ.get("DM_FIRST", "AGFO"), "new_admin_last_name": os.environ.get("DM_LAST", "Admin"), "new_system_email": os.environ.get("DM_SYSTEM_EMAIL", "agfo@agfo.app")}
url = B + (sys.argv[2] if len(sys.argv) > 2 else "/install/")
for step in range(12):
    r = op.open(url); html = r.read().decode("utf-8", "replace"); url = r.geturl()
    path = urllib.parse.urlparse(url).path
    forms = re.findall(r'<form[^>]*>(.*?)</form>', html, re.S)
    print("STEP", step, path, "forms", len(forms))
    if not forms:
        links = re.findall(r'href="(/install/[^"]+)"', html)
        nxt = [l for l in links if l.rstrip("/") not in ("/install", path.rstrip("/")) and "language" not in l]
        if not nxt:
            print(re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", html))[:600]); break
        url = B + nxt[-1]; print("  -> link", nxt[-1]); continue
    f = forms[0]; data = {}
    for m in re.finditer(r'<input[^>]*>', f):
        tag = m.group(0); n = re.search(r'name="([^"]+)"', tag)
        if not n: continue
        v = re.search(r'value="([^"]*)"', tag); data[n.group(1)] = v.group(1) if v else ""
    for m in re.finditer(r'<select[^>]*name="([^"]+)"[^>]*>(.*?)</select>', f, re.S):
        opts = re.findall(r'<option[^>]*value="([^"]*)"([^>]*)>', m.group(2))
        sel = [o for o, a in opts if "selected" in a]
        data[m.group(1)] = sel[0] if sel else (opts[0][0] if opts else "")
        if m.group(1) in want and any(o == want[m.group(1)] for o, _ in opts):
            data[m.group(1)] = want[m.group(1)]
        elif m.group(1) in want:
            print("  options for", m.group(1), [o for o, _ in opts][:8])
    for k in list(data):
        if k in want and k not in ("new_language", "new_timezone", "new_currency"):
            data[k] = want[k]
    print("  fields", {k: ("***" if "pass" in k else v[:30]) for k, v in data.items() if k != "csrf_token"})
    r = op.open(url, urllib.parse.urlencode(data).encode()); body = r.read().decode("utf-8", "replace")
    new = r.geturl()
    err = re.findall(r'(?:alert-danger|invalid-feedback|error)[^>]*>([^<]{3,160})', body)
    if err: print("  msg:", err[:3])
    if new == url and step > 0 and err: break
    url = new
    if "/install/" not in urllib.parse.urlparse(url).path:
        print("DONE ->", url); break
