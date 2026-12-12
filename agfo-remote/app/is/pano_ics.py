#!/usr/bin/env python3
# AGFO Pano -> ortak takvim (ICS). Google Takvim "URL ile ekle" ile abone olunur.
#   pano_ics.py <cfg-dizini> <vikunja-ic-adresi> <cikis-dosyasi> <pano-adresi>
# Her soz bir gunluk etkinliktir ("Söz: Kisi — Konu"); sozu olmayan ama son tarihi olan konu da eklenir.
# Aciklamada gorevliler, soz durumlari, ilerleme ve son nabiz notu yer alir.
import datetime, hashlib, html, json, os, re, sys, urllib.request

cfg, base, out, pano = sys.argv[1], sys.argv[2].rstrip("/"), sys.argv[3], sys.argv[4].rstrip("/")
tok = open(os.path.join(cfg, "is-admin-token")).read().strip()
pid = json.load(open(os.path.join(cfg, "pano.json")))["project_id"]
MARK = re.compile(r"<!--agfo:([a-z]+)=([^>]*?)-->")


def get(path):
    r = urllib.request.Request(base + "/api/v1" + path, headers={"Authorization": "Bearer " + tok})
    with urllib.request.urlopen(r, timeout=30) as x:
        return json.loads(x.read().decode() or "null")


def plain(s):
    return html.unescape(re.sub(r"<[^>]+>", " ", MARK.sub("", s or ""))).strip()


def name(u):
    return (u or {}).get("name") or (u or {}).get("username") or "?"


def esc(s):
    return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def fold(line):
    b = line.encode("utf-8")
    if len(b) <= 74:
        return line
    parts, cur = [], b""
    for ch in line:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > 73:
            parts.append(cur.decode("utf-8")); cur = b""
        cur += e
    parts.append(cur.decode("utf-8"))
    return "\r\n ".join(parts)


flt = urllib.request.quote("project = %d && done = false" % pid)
tasks = get("/tasks?per_page=500&filter=" + flt) or []
now = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
ev = []
for t in tasks:
    cs = get("/tasks/%d/comments" % t["id"]) or []
    soz, pulse = {}, None
    for c in cs:
        m = dict(MARK.findall(c.get("comment") or ""))
        a = c.get("author") or {}
        if "soz" in m:
            soz[a.get("id")] = (m["soz"], a)
        for k_v, v_v in MARK.findall(c.get("comment") or ""):
            if k_v != "sozk":
                continue
            k, _, dd = v_v.partition("@")
            u = next((x for x in t.get("assignees") or [] if str(x.get("id")) == k), {"id": k})
            soz.setdefault(u.get("id"), (dd, u))
        if "nabiz" in m:
            pulse = (m["nabiz"], name(a), plain(c.get("comment")), (c.get("created") or "")[:10])
    pct = int(round((t.get("percent_done") or 0) * 100))
    people = []
    for u in t.get("assignees") or []:
        s = soz.get(u.get("id"))
        people.append("%s: %s" % (name(u), ("söz " + s[0]) if s else "söz bekleniyor"))
    desc = ["İlerleme: %%%d" % pct]
    if people:
        desc.append("Görevliler: " + "; ".join(people))
    if pulse:
        desc.append("Son nabız (%s, %s): %%%s %s" % (pulse[1], pulse[3], pulse[0], pulse[2]))
    d0 = plain(t.get("description"))
    if d0:
        desc.append(d0[:400])
    link = "%s/pano/#k%d" % (pano, t["id"])
    desc.append(link)
    items = [(v[0], "Söz: %s — %s" % (name(v[1]), t["title"]), "s%d-%s" % (t["id"], k)) for k, v in soz.items()]
    due = (t.get("due_date") or "")[:10]
    if not items and due and not due.startswith("0001"):
        items.append((due, t["title"], "k%d" % t["id"]))
    for day, title, key in items:
        try:
            d = datetime.date.fromisoformat(day)
        except ValueError:
            continue
        uid = hashlib.sha1(("agfo-pano-" + key).encode()).hexdigest() + "@agfo-pano"
        ev += ["BEGIN:VEVENT", "UID:" + uid, "DTSTAMP:" + now,
               "DTSTART;VALUE=DATE:" + d.strftime("%Y%m%d"), "DTEND;VALUE=DATE:" + (d + datetime.timedelta(days=1)).strftime("%Y%m%d"),
               "SUMMARY:" + esc("[%%%d] %s" % (pct, title)), "DESCRIPTION:" + esc("\n".join(desc)), "URL:" + link,
               "TRANSP:TRANSPARENT", "END:VEVENT"]

lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//AGFO//Pano//TR", "CALSCALE:GREGORIAN", "METHOD:PUBLISH",
         "X-WR-CALNAME:AGFO Pano", "X-WR-TIMEZONE:Europe/Istanbul", "REFRESH-INTERVAL;VALUE=DURATION:PT1H",
         "X-PUBLISHED-TTL:PT1H"] + ev + ["END:VCALENDAR"]
data = "\r\n".join(fold(l) for l in lines) + "\r\n"
os.makedirs(os.path.dirname(out), exist_ok=True)
open(out + ".tmp", "w", encoding="utf-8", newline="").write(data)
os.chmod(out + ".tmp", 0o644)
os.replace(out + ".tmp", out)
print("%d konu, %d etkinlik" % (len(tasks), ev.count("BEGIN:VEVENT")))
