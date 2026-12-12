#!/usr/bin/env python3
# AGFO Pano <-> online Excel denetim takvimi (OneDrive/Microsoft 365, Microsoft Graph).
#   pano_excel.py <cfg> <vikunja-ic-adresi> <pano-adresi> giris            Microsoft hesabiyla bir kez giris (cihaz kodu)
#   pano_excel.py <cfg> <vikunja-ic-adresi> <pano-adresi> ayar <client_id> <paylasim-linki>
#   pano_excel.py <cfg> <vikunja-ic-adresi> <pano-adresi> esle "<Excel adi>" <kullanici>   (kullanici bos: eslemeyi sil)
#   pano_excel.py <cfg> <vikunja-ic-adresi> <pano-adresi> esleme           eslemeleri ve eslenmemis adlari listele
#   pano_excel.py <cfg> <vikunja-ic-adresi> <pano-adresi> senkron          Excel -> Pano konulari, Pano -> "PANO" sayfasi
#
# Excel duzeni (aylik sayfa, ornek ARALIK'26): 2. satir gunler (B'den itibaren), A sutunu denetci adlari;
# denetci satirinin altindaki "Evrak Hazırlama" / "İlgililere Gönderim" satirlari ve 3. satir "HATIRLATMA".
# Takvimler yalniz okunur. "PANO" sayfasina yazma varsayilan olarak kapali ("yazma ac" ile acilir). Yalniz standart kutuphane.
import base64, datetime, hashlib, html, io, json, os, re, sys, time, urllib.error, urllib.parse, urllib.request, zipfile
import xml.etree.ElementTree as ET

CFG, VK, PANO_URL, CMD = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3].rstrip("/"), sys.argv[4]
ARGS = sys.argv[5:]
CONF_P = os.path.join(CFG, "pano-excel.json")
TOK_P = os.path.join(CFG, "pano-excel-token.json")
STATE_P = os.path.join(CFG, "pano-excel-state.json")
AUTH = "https://login.microsoftonline.com/common/oauth2/v2.0"
GRAPH = "https://graph.microsoft.com/v1.0"
SCOPE = "Files.ReadWrite.All offline_access User.Read"
MONTHS = {"OCAK": 1, "ŞUBAT": 2, "SUBAT": 2, "MART": 3, "NİSAN": 4, "NISAN": 4, "MAYIS": 5, "HAZİRAN": 6, "HAZIRAN": 6,
          "TEMMUZ": 7, "AĞUSTOS": 8, "AGUSTOS": 8, "EYLÜL": 9, "EYLUL": 9, "EKİM": 10, "EKIM": 10, "KASIM": 11, "ARALIK": 12}
MARK = re.compile(r"<!--agfo:([a-z]+)=([^>]*?)-->")
SHEET_OUT = "PANO"
LOOKBACK_DAYS = 7
HORIZON_DAYS = 60   # Pano'ya yalniz onumuzdeki 60 gune kadar baslayan maddeler gelir (gun ilerledikce yenileri eklenir)


def jload(p, d):
    try:
        return json.load(open(p, encoding="utf-8"))
    except Exception:
        return d


def jsave(p, v):
    old = os.umask(0o077)
    open(p + ".tmp", "w", encoding="utf-8").write(json.dumps(v, ensure_ascii=False, indent=1))
    os.umask(old)
    os.replace(p + ".tmp", p)


def http(method, url, body=None, headers=None, form=None, raw=False):
    h = dict(headers or {})
    data = None
    if form is not None:
        data = urllib.parse.urlencode(form).encode(); h["Content-Type"] = "application/x-www-form-urlencoded"
    elif body is not None:
        data = json.dumps(body).encode(); h["Content-Type"] = "application/json"
    r = urllib.request.Request(url, data=data, method=method, headers=h)
    try:
        with urllib.request.urlopen(r, timeout=60) as x:
            b = x.read()
            return x.status, (b if raw else json.loads(b.decode() or "null"))
    except urllib.error.HTTPError as e:
        b = e.read()
        try:
            return e.code, json.loads(b.decode() or "null")
        except Exception:
            return e.code, b[:300]


# ---------------- Microsoft girisi ----------------
def login():
    conf = jload(CONF_P, {})
    if not conf.get("client_id"):
        raise SystemExit("once: ayar <client_id> <paylasim-linki>")
    s, d = http("POST", AUTH + "/devicecode", form={"client_id": conf["client_id"], "scope": SCOPE})
    if s != 200:
        raise SystemExit("cihaz kodu alinamadi: %s %s" % (s, d))
    print("Tarayicida acin: %s" % d["verification_uri"])
    print("Kod: %s" % d["user_code"])
    sys.stdout.flush()
    end = time.time() + int(d.get("expires_in", 900))
    while time.time() < end:
        time.sleep(int(d.get("interval", 5)))
        s, t = http("POST", AUTH + "/token", form={"grant_type": "urn:ietf:params:oauth:grant-type:device_code",
                                                   "client_id": conf["client_id"], "device_code": d["device_code"]})
        if s == 200:
            t["obtained"] = int(time.time())
            jsave(TOK_P, t)
            s2, me = http("GET", GRAPH + "/me", headers={"Authorization": "Bearer " + t["access_token"]})
            print("giris tamam: %s" % ((me or {}).get("userPrincipalName") or (me or {}).get("displayName") or "?"))
            return
        if isinstance(t, dict) and t.get("error") not in ("authorization_pending", "slow_down"):
            raise SystemExit("giris basarisiz: %s" % t.get("error_description", t))
    raise SystemExit("sure doldu, yeniden deneyin")


def ms_token():
    conf, t = jload(CONF_P, {}), jload(TOK_P, None)
    if not t:
        raise SystemExit("Microsoft girisi yok: once 'giris'")
    if time.time() < t.get("obtained", 0) + int(t.get("expires_in", 0)) - 120:
        return t["access_token"]
    s, n = http("POST", AUTH + "/token", form={"grant_type": "refresh_token", "client_id": conf["client_id"],
                                              "refresh_token": t["refresh_token"], "scope": SCOPE})
    if s != 200:
        raise SystemExit("Microsoft oturumu yenilenemedi (yeniden 'giris' gerekli): %s" % (n.get("error_description") if isinstance(n, dict) else n))
    n["obtained"] = int(time.time())
    if "refresh_token" not in n:
        n["refresh_token"] = t["refresh_token"]
    jsave(TOK_P, n)
    return n["access_token"]


def g(method, path, body=None, raw=False):
    s, d = http(method, GRAPH + path, body=body, headers={"Authorization": "Bearer " + ms_token()}, raw=raw)
    return s, d


def drive_item():
    conf = jload(CONF_P, {})
    if conf.get("drive_id") and conf.get("item_id"):
        return conf["drive_id"], conf["item_id"]
    enc = "u!" + base64.urlsafe_b64encode(conf["share_url"].encode()).decode().rstrip("=")
    s, d = g("GET", "/shares/%s/driveItem" % enc)
    if s != 200:
        raise SystemExit("Excel dosyasina erisilemedi (%s): %s" % (s, d))
    conf["drive_id"], conf["item_id"], conf["file_name"] = d["parentReference"]["driveId"], d["id"], d.get("name")
    jsave(CONF_P, conf)
    return conf["drive_id"], conf["item_id"]


# ---------------- xlsx okuma (standart kutuphane) ----------------
NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main",
      "r": "http://schemas.openxmlformats.org/officeDocument/2006/relationships",
      "pr": "http://schemas.openxmlformats.org/package/2006/relationships"}


def col_num(c):
    n = 0
    for ch in c:
        n = n * 26 + ord(ch) - 64
    return n


def col_name(n):
    s = ""
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


def split_ref(ref):
    m = re.match(r"([A-Z]+)(\d+)", ref)
    return col_num(m.group(1)), int(m.group(2))


def read_xlsx(data):
    z = zipfile.ZipFile(io.BytesIO(data))
    shared = []
    if "xl/sharedStrings.xml" in z.namelist():
        for si in ET.fromstring(z.read("xl/sharedStrings.xml")).findall("m:si", NS):
            shared.append("".join(t.text or "" for t in si.iter("{%s}t" % NS["m"])))
    wb = ET.fromstring(z.read("xl/workbook.xml"))
    rels = {r.get("Id"): r.get("Target") for r in ET.fromstring(z.read("xl/_rels/workbook.xml.rels")).findall("pr:Relationship", NS)}
    sheets = {}
    for sh in wb.find("m:sheets", NS).findall("m:sheet", NS):
        target = rels.get(sh.get("{%s}id" % NS["r"]), "")
        path = "xl/" + target.lstrip("/").replace("xl/", "", 1) if not target.startswith("/xl/") else target.lstrip("/")
        if path not in z.namelist():
            continue
        x = ET.fromstring(z.read(path))
        cells = {}
        for c in x.iter("{%s}c" % NS["m"]):
            t, v = c.get("t"), c.find("m:v", NS)
            if t == "s" and v is not None:
                val = shared[int(v.text)]
            elif t == "inlineStr":
                val = "".join(e.text or "" for e in c.iter("{%s}t" % NS["m"]))
            elif v is not None:
                val = v.text
            else:
                continue
            if val is not None and str(val).strip() != "":
                cells[split_ref(c.get("r"))] = str(val).strip()
        merges = []
        mc = x.find("m:mergeCells", NS)
        if mc is not None:
            for m in mc.findall("m:mergeCell", NS):
                a, b = m.get("ref").split(":")
                merges.append((split_ref(a), split_ref(b)))
        sheets[sh.get("name")] = (cells, merges)
    return sheets


def sheet_month(name):
    m = re.match(r"\s*([A-ZÇĞİÖŞÜa-zçğıöşü]+)\s*'?\s*(\d{2,4})", name or "")
    if not m:
        return None
    mon = MONTHS.get(m.group(1).upper().replace("I", "I"))
    if not mon:
        mon = MONTHS.get(m.group(1).upper())
    if not mon:
        return None
    y = int(m.group(2)); y = y + 2000 if y < 100 else y
    return y, mon


def cell_date(val, ym):
    try:
        f = float(val)
        if 20000 < f < 80000:
            return datetime.date(1899, 12, 30) + datetime.timedelta(days=int(f))
    except ValueError:
        pass
    m = re.match(r"\s*(\d{1,2})", val)
    if m and ym:
        try:
            return datetime.date(ym[0], ym[1], int(m.group(1)))
        except ValueError:
            return None
    return None


def extract(sheets):
    """Excel'deki takvim maddelerini cikarir: {anahtar: {...}}"""
    items, names = {}, set()
    today = datetime.date.today()
    for name, (cells, merges) in sheets.items():
        ym = sheet_month(name)
        if not ym or name.strip().upper() == SHEET_OUT:
            continue
        dates = {}
        for (c, r), v in cells.items():
            if r == 2 and c >= 2:
                d = cell_date(v, ym)
                if d:
                    dates[c] = d
        if not dates:
            continue
        span = {}
        for (a, b) in merges:
            span[a] = b
        maxrow = max([r for (_, r) in cells] + [3])
        def lab(r):
            return cells.get((1, r), "").strip().lower()
        def sub(l):
            return l.startswith("evrak") or l.startswith("ilgililere") or l.startswith("i̇lgililere")
        auditor, empty_run = None, 0
        for r in range(3, maxrow + 1):
            label = cells.get((1, r), "")
            low = lab(r)
            row_has = any((c, r) in cells for c in dates)
            empty_run = empty_run + 1 if not label and not row_has else 0
            if empty_run >= 2:
                break   # takvim bitti (alttaki renk aciklamalari okunmaz)
            if r == 3:
                kind, who = "hatirlatma", None
            elif low.startswith("evrak"):
                kind, who = "evrak", auditor
            elif sub(low):
                kind, who = "gonderim", auditor
            elif label and sub(lab(r + 1)):
                auditor = re.sub(r"\s+", " ", label).strip(); names.update(n.strip() for n in auditor.split("/") if n.strip())
                kind, who = "denetim", auditor
            elif label:
                auditor, kind, who = None, None, None
            else:
                kind, who = ("not" if auditor else None), auditor
            if kind is None:
                continue
            for c in sorted(dates):
                v = cells.get((c, r))
                if not v or v.strip().lower() in ("x", "-", "–", "."):
                    continue
                end_c = span.get((c, r), (c, r))[0]
                start, end = dates[c], dates.get(end_c, dates[c])
                if end < today - datetime.timedelta(days=LOOKBACK_DAYS) or start > today + datetime.timedelta(days=HORIZON_DAYS):
                    continue
                ref = "%s%d" % (col_name(c), r) + ("" if end_c == c else ":%s%d" % (col_name(end_c), span[(c, r)][1]))
                text = re.sub(r"\s+", " ", v)
                if kind == "denetim":
                    # ayni denetim/egitim birden fazla denetcinin satirindaysa tek konu, cok gorevli
                    key = "%s|denetim|%s|%s|%s" % (name, hashlib.sha1(text.lower().encode()).hexdigest()[:12], start, end)
                    if key in items:
                        if who and who not in items[key]["who"].split(" / "):
                            items[key]["who"] += " / " + who
                        items[key]["ref"] += "," + ref
                        continue
                else:
                    key = "%s|%s" % (name, ref)
                items[key] = {"sheet": name, "ref": ref, "kind": kind, "who": who, "text": text,
                              "start": start.isoformat(), "end": end.isoformat()}
    return items, names


# ---------------- Vikunja ----------------
def vk(method, path, body=None):
    tok = open(os.path.join(CFG, "is-admin-token")).read().strip()
    for i in range(6):
        s, d = http(method, VK + "/api/v1" + path, body=body, headers={"Authorization": "Bearer " + tok})
        if s != 500:
            return s, d
        time.sleep(0.5 * (i + 1))   # SQLite "database is locked": kisa bekleyip yeniden dene
    return s, d


def esc(s):
    return html.escape(s)


def title_for(it):
    t = it["text"]
    if it["kind"] == "evrak":
        return "Evrak hazırlama: %s — %s" % (t, it["who"])
    if it["kind"] == "gonderim":
        return "İlgililere gönderim: %s — %s" % (t, it["who"])
    if it["kind"] == "denetim" and it["who"] and " / " in it["who"]:
        return t
    if it["kind"] in ("denetim", "not"):
        return "%s — %s" % (t, it["who"])
    return t


def public_url(u):
    m = re.search(r"docs\.google\.com/spreadsheets/d/([A-Za-z0-9_-]+)", u) or re.search(r"[?&]id=([A-Za-z0-9_-]+)", u)
    if m and "google" in u:
        return "https://drive.google.com/uc?export=download&id=" + m.group(1)
    return u


def onedrive_ready():
    conf = jload(CONF_P, {})
    return bool(conf.get("share_url") and conf.get("client_id") and jload(TOK_P, None))


def sync():
    conf, state = jload(CONF_P, {}), jload(STATE_P, {"cells": {}})
    pid = json.load(open(os.path.join(CFG, "pano.json")))["project_id"]
    items, names, did, iid = {}, set(), None, None
    # herkese acik baglantili takvimler (ornek: Google Drive'daki 2027 takvimi): yalniz okunur
    for u in conf.get("acik", []):
        s, data = http("GET", public_url(u), headers={"User-Agent": "AGFO-Pano"}, raw=True)
        if s != 200 or not data[:2] == b"PK":
            print("indirilemedi (%s): %s" % (s, u[:80])); continue
        it, nm = extract(read_xlsx(data)); items.update(it); names |= nm
    # Microsoft hesabiyla baglanan OneDrive takvimi (okuma + PANO sayfasi)
    if onedrive_ready():
        did, iid = drive_item()
        s, data = g("GET", "/drives/%s/items/%s/content" % (did, iid), raw=True)
        if s != 200:
            print("OneDrive Excel indirilemedi: %s" % s)
        else:
            it, nm = extract(read_xlsx(data)); items.update(it); names |= nm
    if not conf.get("acik") and not onedrive_ready():
        print("takvim kaynagi yok; atlandi"); return
    esleme = conf.get("esleme", {})
    s, users = vk("GET", "/projects/%d/projectusers" % pid)
    uid = {u["username"]: u["id"] for u in (users or [])}
    made = changed = gone = 0
    cells = state.setdefault("cells", {})
    for key, it in items.items():
        ttl = title_for(it)
        sig = hashlib.sha1(json.dumps([ttl, it["end"], it["who"], sorted(esleme.get(n.strip(), "") for n in (it["who"] or "").split("/"))], ensure_ascii=False).encode()).hexdigest()
        rec = cells.get(key)
        users_ = [esleme[n.strip()] for n in (it["who"] or "").split("/") if esleme.get(n.strip())]
        due = it["end"] + "T15:00:00Z"
        if rec and rec.get("sig") == sig:
            continue
        if rec and rec.get("sig") == "yeniden":
            s, t = vk("GET", "/tasks/%d" % rec["task"])
            if s == 200:
                have = {a.get("id") for a in t.get("assignees") or []}
                ok = True
                for user in users_:
                    if user in uid and uid[user] not in have:
                        if vk("PUT", "/tasks/%d/assignees" % rec["task"], {"user_id": uid[user]})[0] not in (200, 201):
                            ok = False
                        else:
                            vk("PUT", "/tasks/%d/comments" % rec["task"], {"comment": "<p>Excel takviminden atandı</p><!--agfo:cagri=%d--><!--agfo:sozk=%d@%s-->" % (uid[user], uid[user], it["end"])})
                if ok:
                    rec["sig"] = sig
                continue
        if rec:
            s, t = vk("GET", "/tasks/%d" % rec["task"])
            if s == 200:
                t["title"] = ttl; t["due_date"] = due
                vk("POST", "/tasks/%d" % rec["task"], t)
                have = {a.get("id") for a in t.get("assignees") or []}
                for user in users_:
                    if user in uid and uid[user] not in have:
                        vk("PUT", "/tasks/%d/assignees" % rec["task"], {"user_id": uid[user]})
                        vk("PUT", "/tasks/%d/comments" % rec["task"], {"comment": "<p>Excel takviminden atandı</p><!--agfo:cagri=%d--><!--agfo:sozk=%d@%s-->" % (uid[user], uid[user], it["end"])})
                vk("PUT", "/tasks/%d/comments" % rec["task"], {"comment": "<p>Excel takviminde değişti: %s</p>" % esc(it["text"])})
                rec["sig"] = sig; changed += 1
                continue
        desc = "<p>Kaynak: %s · %s · %s</p>" % (esc(conf.get("file_name") or "Excel"), esc(it["sheet"]), it["ref"])
        if it["start"] != it["end"]:
            desc += "<p>%s – %s</p>" % (it["start"], it["end"])
        s, t = vk("PUT", "/projects/%d/tasks" % pid, {"title": ttl, "description": desc, "due_date": due})
        if s not in (200, 201):
            print("konu acilamadi: %s %s" % (s, t)); continue
        tid = t["id"]
        extra = "<!--agfo:excel=%s-->" % esc(key)
        ok = True
        for user in users_:
            if user in uid:
                if vk("PUT", "/tasks/%d/assignees" % tid, {"user_id": uid[user]})[0] not in (200, 201):
                    ok = False
                extra += "<!--agfo:cagri=%d--><!--agfo:sozk=%d@%s-->" % (uid[user], uid[user], it["end"])
        vk("PUT", "/tasks/%d/comments" % tid, {"comment": "<p>Excel takviminden geldi</p>" + extra})
        cells[key] = {"task": tid, "sig": sig if ok else "yeniden"}   # atama basarisizsa sonraki turda tamamlanir
        jsave(STATE_P, state)
        made += 1
    for key in list(cells):
        if key in items or cells[key].get("gone"):
            continue
        sheet = key.split("|")[0]
        ym = sheet_month(sheet)
        # gecmise kayan (bakis penceresinden cikan) maddeler silinmis sayilmaz
        if ym and datetime.date(ym[0], ym[1], 28) < datetime.date.today() - datetime.timedelta(days=LOOKBACK_DAYS + 31):
            continue
        vk("PUT", "/tasks/%d/comments" % cells[key]["task"], {"comment": "<p>Excel takviminde bu madde artık yok</p>"})
        cells[key]["gone"] = True; gone += 1
    state["names"] = sorted(names)
    state["last"] = datetime.datetime.now().isoformat(timespec="seconds")
    jsave(STATE_P, state)
    # takvimlere yazma kapali: yalniz "yaz": true ayariyla (agfo-pano-excel yazma ac) acilir
    wrote = write_pano_sheet(did, iid, pid) if (did and conf.get("yaz") is True) else 0
    print("Excel: %d madde · %d yeni konu · %d güncellendi · %d kaldırıldı · PANO sayfası %d satır" % (len(items), made, changed, gone, wrote))
    miss = sorted(n for n in names if n not in esleme)
    if miss:
        print("Eşlenmemiş adlar: " + ", ".join(miss))


def write_pano_sheet(did, iid, pid):
    flt = urllib.parse.quote("project = %d && done = false" % pid)
    s, tasks = vk("GET", "/tasks?per_page=500&sort_by=due_date&order_by=asc&filter=" + flt)
    rows = [["Konu", "Görevliler", "Söz", "İlerleme %", "Son nabız", "Son hareket", "Bağlantı"]]
    for t in tasks or []:
        s, cs = vk("GET", "/tasks/%d/comments" % t["id"])
        soz, pulse, last = {}, "", (t.get("created") or "")[:16]
        for c in cs or []:
            m = dict(MARK.findall(c.get("comment") or ""))
            a = c.get("author") or {}
            last = max(last, (c.get("created") or "")[:16])
            if "soz" in m:
                soz[a.get("id")] = m["soz"]
            for k_v, v_v in MARK.findall(c.get("comment") or ""):
                if k_v == "sozk":
                    k, _, d = v_v.partition("@")
                    soz.setdefault(int(k) if k.isdigit() else k, d)
            if "nabiz" in m:
                pulse = "%%%s %s" % (m["nabiz"], html.unescape(re.sub(r"<[^>]+>", " ", MARK.sub("", c.get("comment") or ""))).strip())
        people = [(u.get("name") or u.get("username")) for u in t.get("assignees") or []]
        sozs = ["%s: %s" % ((u.get("name") or u.get("username")), soz.get(u.get("id"), "bekleniyor")) for u in t.get("assignees") or []]
        rows.append([t["title"], ", ".join(people), "; ".join(sozs), int(round((t.get("percent_done") or 0) * 100)), pulse[:200],
                     last.replace("T", " "), "%s/pano/#k%d" % (PANO_URL, t["id"])])
    base = "/drives/%s/items/%s/workbook" % (did, iid)
    s, ws = g("GET", base + "/worksheets")
    if not any(w.get("name") == SHEET_OUT for w in (ws or {}).get("value", [])):
        s, d = g("POST", base + "/worksheets/add", {"name": SHEET_OUT})
        if s not in (200, 201):
            print("PANO sayfasi acilamadi: %s %s" % (s, d)); return 0
    sheet = base + "/worksheets('%s')" % SHEET_OUT
    g("POST", sheet + "/range(address='A1:G1000')/clear", {"applyTo": "Contents"})
    addr = "A1:G%d" % len(rows)
    s, d = g("PATCH", sheet + "/range(address='%s')" % addr, {"values": rows})
    if s != 200:
        print("PANO sayfasina yazilamadi: %s %s" % (s, d)); return 0
    g("PATCH", sheet + "/range(address='A1:G1')/format/font", {"bold": True})
    return len(rows) - 1


# ---------------- komutlar ----------------
if CMD == "giris":
    login()
elif CMD == "ayar" and len(ARGS) >= 2:
    conf = jload(CONF_P, {})
    conf.update({"client_id": ARGS[0], "share_url": ARGS[1]}); conf.pop("drive_id", None); conf.pop("item_id", None)
    jsave(CONF_P, conf); print("ayar kaydedildi")
elif CMD == "esle" and len(ARGS) >= 1:
    conf = jload(CONF_P, {})
    e = conf.setdefault("esleme", {})
    if len(ARGS) > 1 and ARGS[1]:
        e[ARGS[0]] = ARGS[1]
    else:
        e.pop(ARGS[0], None)
    jsave(CONF_P, conf); print("esleme: %s -> %s" % (ARGS[0], e.get(ARGS[0], "(yok)")))
elif CMD == "esleme":
    conf, state = jload(CONF_P, {}), jload(STATE_P, {})
    for k, v in sorted(conf.get("esleme", {}).items()):
        print("%s -> %s" % (k, v))
    miss = [n for n in state.get("names", []) if n not in conf.get("esleme", {})]
    if miss:
        print("eslenmemis: " + ", ".join(miss))
elif CMD == "yazma" and ARGS and ARGS[0] in ("ac", "kapat"):
    conf = jload(CONF_P, {})
    conf["yaz"] = ARGS[0] == "ac"
    jsave(CONF_P, conf); print("takvime yazma " + ("acik" if conf["yaz"] else "kapali"))
elif CMD == "acik-ekle" and ARGS:
    conf = jload(CONF_P, {})
    if ARGS[0] not in conf.setdefault("acik", []):
        conf["acik"].append(ARGS[0])
    jsave(CONF_P, conf); print("acik takvim eklendi (%d)" % len(conf["acik"]))
elif CMD == "acik-sil" and ARGS:
    conf = jload(CONF_P, {})
    conf["acik"] = [u for u in conf.get("acik", []) if u != ARGS[0]]
    jsave(CONF_P, conf); print("kaldirildi")
elif CMD == "senkron":
    import fcntl
    lk = open(os.path.join(CFG, "pano-excel.lock"), "w")
    try:
        fcntl.flock(lk, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        print("baska bir senkron calisiyor; atlandi"); sys.exit(0)
    sync()
else:
    raise SystemExit("komut: acik-ekle <link> | acik-sil <link> | giris | ayar <client_id> <link> | esle \"Ad\" kullanici | esleme | yazma ac|kapat | senkron")
