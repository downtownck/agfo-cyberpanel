"""AGFO Deploy Center web panel (HTTPS, light theme). Python 3.8+ stdlib only."""
import base64
import hashlib
import hmac
import ipaddress
import json
import re
import os
import secrets
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

import dc

PANEL_CFG = os.path.join(dc.STATE, "panel-config.json")
SESSION_FILE = os.path.join(dc.STATE, "sessions.json")  # 1.1.2: sessions survive service restarts
SESSIONS = {}
FAILS = {}
SESSION_TTL = 8 * 3600
BUSY = threading.Lock()


def load_sessions():
    now = time.time()
    SESSIONS.update({k: v for k, v in dc.jload(SESSION_FILE, {}).items() if isinstance(v, (int, float)) and v > now})


def save_sessions():
    now = time.time()
    for k in [k for k, v in SESSIONS.items() if v <= now]:
        SESSIONS.pop(k, None)
    try:
        dc.jsave(SESSION_FILE, dict(SESSIONS))
    except OSError:
        pass


def cfg():
    return dc.jload(PANEL_CFG, {})


TS_NETS = (ipaddress.ip_network("100.64.0.0/10"), ipaddress.ip_network("fd7a:115c:a1e0::/48"))


def personal_tailscale(ip, deny):
    """2.17.0: a Tailscale device that is not one of the servers."""
    try:
        a = ipaddress.ip_address(str(ip))
    except ValueError:
        return False
    a = getattr(a, "ipv4_mapped", None) or a
    return any(a.version == n.version and a in n for n in TS_NETS) and str(a) not in {str(d) for d in deny}


def pbkdf(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200000).hex()


def busy(job):
    """2.14.1: the refused job never ran; without this its record would stay "running"."""
    try:
        os.remove(os.path.join(dc.JOBS, job["id"] + ".json"))
    except OSError:
        pass
    return ValueError("başka bir iş çalışıyor")


def run_bg(name, fn):
    if not BUSY.acquire(blocking=False):
        return False

    def wrap():
        try:
            fn()
        except Exception as exc:
            dc.audit("bg_error", task=name, error=str(exc)[:300])
        finally:
            BUSY.release()
    threading.Thread(target=wrap, daemon=True).start()
    return True


PAGE = r"""<!doctype html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AGFO WP Control Center</title><style>
:root{color-scheme:light;--bg:#f2f4fb;--surface:#fff;--surface-2:#f0f3ff;--line:#e1e5f5;--fg:#1d2144;--fg-dim:#5a5f86;--accent:#1f63f0;--accent-soft:#e8edff;--ok:#007a64;--ok-soft:#e3f8f2;--warn:#a85d00;--warn-soft:#fff5dc;--err:#c81e42;--err-soft:#ffe8ec;--r:12px;--sh:0 1px 2px rgba(23,32,92,.06),0 6px 18px rgba(23,32,92,.08);--hot:linear-gradient(90deg,#ff5f3d,#ff3d7f);--blue:linear-gradient(90deg,#1f63f0,#5a45f0)}
*{box-sizing:border-box}[hidden]{display:none!important}html,body{height:100%}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{color:#1e40af}
button{font:inherit;cursor:pointer}
.app{display:grid;grid-template-columns:232px 1fr;min-height:100vh}
aside{background:#0f1b2d;color:#c9d4e3;padding:22px 14px;display:flex;flex-direction:column;gap:6px;position:sticky;top:0;height:100vh}
.brand{display:flex;align-items:center;gap:10px;color:#fff;font-weight:700;font-size:15px;padding:0 8px 18px}
.brand i{width:30px;height:30px;border-radius:9px;background:linear-gradient(135deg,#3b82f6,#1d4ed8);display:grid;place-items:center;font-style:normal}
.nav{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:9px 12px;border-radius:9px;border:0;background:none;color:inherit;text-align:left;width:100%}
.nav:hover{background:rgba(255,255,255,.06);color:#fff}.nav.on{background:rgba(59,130,246,.18);color:#fff}
.nav b{font-weight:600;font-size:12px;background:rgba(255,255,255,.1);border-radius:99px;padding:1px 8px}
.side-foot{margin-top:auto;font-size:12px;color:#8a9ab0;padding:0 8px}
main{padding:28px 32px;max-width:1440px;width:100%}
.top{display:flex;align-items:center;gap:14px;margin-bottom:22px}.top h1{font-size:22px;margin:0;letter-spacing:-.01em}.top .sp{flex:1}.dim{color:var(--fg-dim)}
.btn{display:inline-flex;align-items:center;gap:8px;border:1px solid transparent;border-radius:9px;padding:8px 14px;background:var(--accent);color:#fff;font-weight:600;transition:background .15s,transform .15s}
.btn:hover{background:#1e40af}.btn:active{transform:translateY(1px)}.btn:focus-visible,.nav:focus-visible,.chip:focus-visible,.icon:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.btn.ghost{background:var(--surface);color:var(--fg);border-color:var(--line)}.btn.ghost:hover{background:var(--surface-2)}
.btn.danger{background:var(--err)}.btn.danger:hover{background:#991b1b}.btn:disabled{opacity:.45;cursor:default}
.stats{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:14px;margin-bottom:20px}
.stat{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:16px 18px;box-shadow:var(--sh)}
.stat span{display:block;font-size:12px;color:var(--fg-dim);font-weight:600;text-transform:uppercase;letter-spacing:.06em}.stat strong{font-size:26px;letter-spacing:-.02em}
.stat.warn strong{color:var(--warn)}.stat.err strong{color:var(--err)}
.bar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-bottom:14px}
.search{flex:1;min-width:220px;display:flex;align-items:center;gap:8px;background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:0 12px}
.search input{border:0;outline:0;background:transparent;font:inherit;padding:10px 0;width:100%}
.chip{border:1px solid var(--line);background:var(--surface);border-radius:99px;padding:6px 12px;color:var(--fg-dim);font-weight:600;font-size:13px}
.selall{display:inline-flex;gap:6px;align-items:center;border:1px solid var(--line);background:var(--surface);border-radius:99px;padding:6px 12px;font-weight:600;font-size:13px;color:var(--fg-dim);cursor:pointer}.selall input{accent-color:var(--accent)}
.chip.on{background:var(--fg);border-color:var(--fg);color:#fff}
.list{display:grid;gap:10px}
.row{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:14px 16px;display:grid;grid-template-columns:minmax(220px,1.1fr) minmax(0,2.4fr) auto;gap:16px;align-items:center;box-shadow:var(--sh)}
.row h3{margin:0;font-size:14.5px}.row .meta{font-size:12px;color:var(--fg-dim);display:flex;gap:8px;flex-wrap:wrap;align-items:center}
.tag{font-size:11px;font-weight:700;border-radius:6px;padding:1px 7px;background:var(--surface-2);color:var(--fg-dim)}.tag.third{background:var(--warn-soft);color:var(--warn)}.tag.pend{background:var(--accent-soft);color:var(--accent)}
.pills{display:flex;flex-wrap:wrap;gap:6px}
.pill{display:inline-flex;align-items:center;gap:6px;font-size:12px;border:1px solid var(--line);border-radius:99px;padding:3px 9px;background:#fff;white-space:nowrap}
.pill i{width:7px;height:7px;border-radius:50%;background:var(--ok)}.pill.older i{background:var(--warn)}.pill.differs i{background:var(--err)}.pill.newer i{background:var(--accent)}.pill.unknown i{background:#9aa5b4}
.pill.inactive{opacity:.6}.pill em{font-style:normal;color:var(--fg-dim)}
.acts{display:flex;gap:6px}
.icon{border:1px solid var(--line);background:#fff;border-radius:9px;padding:7px 11px;font-weight:600;color:var(--fg)}.icon:hover{background:var(--surface-2)}.icon.rm{color:var(--err)}
.row .ck{display:flex;align-items:flex-start;gap:12px}.row .ck input{margin-top:3px;width:16px;height:16px;accent-color:var(--accent)}
.row.picked{border-color:var(--accent);box-shadow:0 0 0 1px var(--accent),var(--sh)}
.bulk{position:sticky;bottom:16px;z-index:5;display:flex;align-items:center;gap:10px;background:#0f1b2d;color:#fff;border-radius:12px;padding:10px 14px;margin-top:14px;box-shadow:0 12px 30px rgba(15,27,45,.25)}
.bulk .sp{flex:1}.bulk .icon{background:transparent;color:#fff;border-color:rgba(255,255,255,.25)}.bulk .icon:hover{background:rgba(255,255,255,.1)}.bulk .icon.rm{color:#fca5a5}
.opt{display:flex;align-items:center;gap:8px;padding:10px 12px;margin-top:12px;border-radius:10px;background:var(--surface-2);font-weight:600}.opt input{width:16px;height:16px;accent-color:var(--accent)}
.grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(300px,1fr));gap:14px}
.sc{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:16px 18px;box-shadow:var(--sh);display:flex;flex-direction:column;gap:10px;border-top:3px solid var(--ok)}
.sc.warn{border-top-color:var(--warn)}.sc.err{border-top-color:var(--err)}
.sc h3{margin:0;font-size:15px;display:flex;align-items:center;gap:8px}.sc h3 a{color:var(--fg)}.sc h3 a:hover{color:var(--accent)}
.kv{display:grid;grid-template-columns:repeat(3,1fr);gap:8px}.kv div{background:var(--surface-2);border-radius:9px;padding:7px 9px}.kv span{display:block;font-size:11px;color:var(--fg-dim);font-weight:600;text-transform:uppercase;letter-spacing:.04em}.kv b{font-size:13.5px}
.kv b.bad{color:var(--err)}.kv b.mid{color:var(--warn)}
.sc .note{font-size:12px;color:var(--err);background:var(--err-soft);border-radius:8px;padding:6px 9px;word-break:break-all}
.sc .acts a{border:1px solid var(--line);border-radius:9px;padding:6px 11px;font-weight:600;color:var(--fg);font-size:13px}.sc .acts a:hover{background:var(--surface-2)}
.tg{margin-bottom:22px}.tg h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--fg-dim);margin:0 0 10px}
.tc{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:14px 16px;box-shadow:var(--sh);display:flex;align-items:center;gap:10px}.tc b{flex:1}
.tc a{border:1px solid var(--line);border-radius:9px;padding:6px 12px;font-weight:600;font-size:13px;color:var(--fg)}.tc a:hover{background:var(--accent-soft);border-color:var(--accent);color:var(--accent)}
.tc small{color:var(--fg-dim);font-size:11px}
.empty{padding:40px;text-align:center;color:var(--fg-dim);background:var(--surface);border:1px dashed var(--line);border-radius:var(--r)}
.card{background:var(--surface);border:1px solid var(--line);border-radius:var(--r);padding:20px;box-shadow:var(--sh)}
.drop{border:2px dashed var(--line);border-radius:var(--r);padding:44px;text-align:center;background:var(--surface);transition:border-color .15s,background .15s}.drop.over{border-color:var(--accent);background:var(--accent-soft)}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:10px 12px;border-bottom:1px solid var(--line)}th{font-size:12px;color:var(--fg-dim);text-transform:uppercase;letter-spacing:.05em}
.st-done{color:var(--ok);font-weight:600}.st-partial{color:var(--warn);font-weight:600}.st-failed{color:var(--err);font-weight:600}.st-running{color:var(--warn);font-weight:600}
pre{background:#0f1b2d;color:#d6e2f2;padding:14px;border-radius:10px;white-space:pre-wrap;font:12px/1.6 ui-monospace,Menlo,Consolas,monospace;max-height:460px;overflow:auto;margin:0}
dialog{border:0;border-radius:16px;padding:0;width:min(640px,94vw);box-shadow:0 30px 80px rgba(15,27,45,.3)}dialog::backdrop{background:rgba(15,27,45,.45)}
.dh{padding:18px 22px;border-bottom:1px solid var(--line);display:flex;align-items:center;gap:10px}.dh h2{margin:0;font-size:17px}.db{padding:16px 22px;max-height:60vh;overflow:auto}.df{padding:14px 22px;border-top:1px solid var(--line);display:flex;gap:8px;justify-content:flex-end;background:var(--surface-2)}
.tl{display:flex;align-items:center;gap:10px;padding:8px 0;border-bottom:1px solid var(--line)}.tl:last-child{border:0}.tl .r{margin-left:auto;color:var(--fg-dim);font-size:12px}
select,input[type=text],input[type=password]{font:inherit;padding:8px 10px;border:1px solid var(--line);border-radius:9px;background:#fff}
.toast{position:fixed;right:22px;bottom:22px;display:grid;gap:8px;z-index:99}.toast div{background:#0f1b2d;color:#fff;padding:10px 14px;border-radius:10px;box-shadow:var(--sh);animation:in .2s ease}.toast .e{background:var(--err)}
@keyframes in{from{opacity:0;transform:translateY(6px)}to{opacity:1;transform:none}}
#login{max-width:360px;margin:14vh auto}.login-card{background:var(--surface);border:1px solid var(--line);border-radius:16px;padding:28px;box-shadow:var(--sh)}
@media(max-width:980px){.app{grid-template-columns:1fr}aside{position:static;height:auto;flex-direction:row;flex-wrap:wrap}.side-foot{display:none}.stats{grid-template-columns:repeat(2,1fr)}.row{grid-template-columns:1fr}}
@media(prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
/* 2.17.0: Domain Center look */
body{background:var(--bg);background-image:radial-gradient(1200px 400px at 100% -10%,rgba(122,60,240,.08),transparent 60%),radial-gradient(900px 360px at 0% 110%,rgba(31,99,240,.07),transparent 60%);background-attachment:fixed}
html{scrollbar-width:thin;scrollbar-color:rgba(90,69,240,.35) transparent}
a:hover{color:#7a3cf0}
.app{grid-template-columns:250px 1fr}
aside{background:linear-gradient(180deg,#17205c 0%,#2b1a6b 55%,#3d1773 100%);color:#d9ddff;padding:0 10px 16px;gap:3px;box-shadow:4px 0 24px rgba(23,32,92,.25);overflow-y:auto;scrollbar-width:thin;scrollbar-color:rgba(255,255,255,.28) transparent}
.brand{font-weight:500}.brand i{background:var(--hot);color:#fff}
aside .brand{margin:0 -10px 10px;padding:13px 18px;min-height:57px;background:rgba(0,0,0,.18);border-bottom:1px solid rgba(255,255,255,.12)}
.nav{border-radius:8px;transition:background-color .15s,transform .15s}.nav:hover{background:rgba(255,255,255,.12);transform:translateX(2px)}
.nav.on{background:var(--hot);box-shadow:0 6px 16px rgba(255,61,127,.35)}.nav.on b{background:rgba(255,255,255,.25)}
.nav:focus-visible{outline:2px solid #ffb48f;outline-offset:1px}.side-foot{color:#aab0e0}
main{padding:0 28px 28px;max-width:none}main>:not(.top){max-width:1440px}
.top{position:relative;background:#fff;margin:0 -28px 24px;padding:9px 28px;min-height:57px;flex-wrap:wrap}
.top::after{content:"";position:absolute;left:0;right:0;bottom:0;height:3px;background:linear-gradient(90deg,#1f63f0,#7a3cf0 45%,#ff3d7f 75%,#ff5f3d)}
.top h1{font-size:20px;font-weight:600;color:#17205c}
.btn{border-radius:8px;background:var(--blue);box-shadow:0 3px 10px rgba(31,99,240,.28)}.btn:hover{background:linear-gradient(90deg,#1a55d6,#6a3ae6);box-shadow:0 5px 14px rgba(90,69,240,.35)}
.btn.ghost{background:#fff;color:#1a55d6;border-color:#1f63f0;box-shadow:none}.btn.ghost:hover{background:#1f63f0;color:#fff}
.btn.danger{background:#d42548;box-shadow:none}.btn.danger:hover{background:#a3122f}
.stat{border:0;color:#fff;background:linear-gradient(135deg,#1f63f0,#5a45f0)}.stat:nth-child(2){background:linear-gradient(135deg,#007f69,#0a7fae)}.stat:nth-child(3){background:linear-gradient(135deg,#e0452a,#d9266a)}.stat:nth-child(4){background:linear-gradient(135deg,#7a3cf0,#a32bc8)}
.stat span{color:#fff;opacity:.92}.stat strong,.stat.warn strong,.stat.err strong{color:#fff}
.row,.tc,.card,.login-card{border:0}.sc{border-width:4px 0 0}
.row.picked{box-shadow:0 0 0 2px #7a3cf0,var(--sh)}
.chip.on{background:var(--hot);border-color:transparent;color:#fff;box-shadow:0 4px 12px rgba(255,61,127,.3)}
.search:focus-within,select:focus,input[type=text]:focus,input[type=password]:focus{border-color:#7a3cf0;box-shadow:0 0 0 3px rgba(122,60,240,.15);outline:0}
.icon,.sc .acts a,.tc a{border-color:#d3d8ef;color:#2b3a8f}.icon:hover{border-color:#7a3cf0}.icon.rm{color:var(--err)}
.row h3,.sc h3 a,.dh h2,.card h3{color:#17205c}th{background:#f7f8fd;color:#3b3f6b}tbody tr:hover>td{background:#f6f8ff}
pre{background:#0f1536;color:#d9ddff}.bulk,.toast div{background:#17205c}.toast .e{background:var(--err)}
dialog::backdrop{background:rgba(23,32,92,.45)}.dh{position:relative}.dh::before{content:"";position:absolute;left:0;top:0;bottom:0;width:4px;background:linear-gradient(180deg,#1f63f0,#7a3cf0)}
#login .login-card{position:relative;overflow:hidden}#login .login-card::before{content:"";position:absolute;left:0;right:0;top:0;height:4px;background:linear-gradient(90deg,#1f63f0,#7a3cf0 45%,#ff3d7f 75%,#ff5f3d)}
@media(max-width:980px){.app{grid-template-columns:1fr}aside{padding:0 10px 10px;overflow:visible}aside .brand{flex:1 0 100%;margin-bottom:6px}.nav{width:auto}main{padding:0 16px 20px}.top{margin:0 -16px 18px;padding:9px 16px}}
html.embed .app{grid-template-columns:1fr;min-height:0}
html.embed aside{position:sticky;top:0;z-index:20;height:auto;flex-direction:row;align-items:center;flex-wrap:wrap;gap:4px;padding:8px 16px;background:linear-gradient(90deg,#17205c,#2b1a6b 60%,#3d1773);box-shadow:0 2px 10px rgba(23,32,92,.25)}
html.embed aside{overflow:visible}html.embed .brand{flex:0 0 auto;margin:0;padding:0 12px 0 0;min-height:0;background:none;border:0;font-size:14px}html.embed .top{margin:0 -24px 20px}html.embed .nav:hover{transform:none}html.embed .brand i{width:26px;height:26px;background:linear-gradient(135deg,#ff5f3d,#ff3d7f)}
html.embed .nav{width:auto;padding:7px 12px;color:#d9ddff}html.embed .nav.on{background:linear-gradient(90deg,#ff5f3d,#ff3d7f);color:#fff;box-shadow:0 4px 12px rgba(255,61,127,.3)}
html.embed .nav b{margin-left:6px}html.embed .side-foot{margin:0 0 0 auto;color:#aab0e0}
html.embed main{padding:0 24px 20px;max-width:none}
@media(max-width:820px){#v-install table,#v-backup table,#v-rescue table,#v-install tbody,#v-backup tbody,#v-rescue tbody,#v-install tr,#v-backup tr,#v-rescue tr,#v-install td,#v-backup td,#v-rescue td{display:block;width:100%}
#v-install thead,#v-backup thead,#v-rescue thead{display:none}#v-install tr,#v-backup tr,#v-rescue tr{border-bottom:1px solid var(--line);padding:10px 14px}
#v-install td,#v-backup td,#v-rescue td{border:0;padding:3px 0;text-align:left!important;white-space:normal!important}
#v-install td:nth-child(2)::before,#bl td:nth-child(2)::before{content:'Sunucu: ';color:var(--fg-dim)}#bl td:nth-child(3)::before{content:'WP ';color:var(--fg-dim)}#bl td:nth-child(4)::before{content:'Yedek: ';color:var(--fg-dim)}#bl td:nth-child(5)::before{content:'Son: ';color:var(--fg-dim)}
#bbl td:nth-child(4)::before{content:'Boyut: ';color:var(--fg-dim)}}
html.embed main{overflow-x:hidden}

</style><script>try{if(window.self!==window.top||/[?&]embed=1/.test(location.search))document.documentElement.classList.add('embed')}catch(e){document.documentElement.classList.add('embed')}</script></head><body>
<div id="login" hidden><div class="login-card"><div class="brand" style="color:var(--fg);padding:0 0 16px"><i>↗</i>AGFO WP Control Center</div><div style="display:flex;gap:8px"><input id="pw" type="password" placeholder="Şifre" style="flex:1"><button class="btn" id="lg">Giriş</button></div><p id="lgerr" style="color:var(--err);margin:10px 0 0"></p></div></div>
<div class="app" id="app" hidden>
<aside><div class="brand"><i>↗</i>WP Control Center</div>
<button class="nav on" data-v="sites">Siteler <b id="n-sites">0</b></button>
<button class="nav" data-v="install">WP kur</button>
<button class="nav" data-v="backup">Yedekler</button>
<button class="nav" data-v="rescue">Kurtarma <b id="n-rescue" hidden>0</b></button>
<button class="nav" data-v="plugin">Eklentiler <b id="n-plugin">0</b></button>
<button class="nav" data-v="theme">Temalar <b id="n-theme">0</b></button>
<button class="nav" data-v="archive">Arşiv <b id="n-archive">0</b></button>
<button class="nav" data-v="upload">Yükle</button>
<button class="nav" data-v="jobs">İşler</button>
<div class="side-foot" id="scanned"></div></aside>
<main>
<div class="top"><h1 id="title">Siteler</h1><span class="sp"></span><span class="dim" id="hat"></span><button class="btn ghost" id="hre">Yenile</button><button class="btn ghost" id="scan" hidden>Tara</button></div>
<section id="v-sites"><div class="stats"><div class="stat"><span>Site</span><strong id="h-all">0</strong></div><div class="stat err"><span>Sorunlu</span><strong id="h-err">0</strong></div><div class="stat warn"><span>Uyarı</span><strong id="h-warn">0</strong></div><div class="stat"><span>Boş disk</span><strong id="h-disk" style="font-size:16px">—</strong></div></div><div class="bar"><label class="search">⌕<input id="hq" placeholder="Ara"></label><button class="chip on" data-h="all">Tümü</button><button class="chip" data-h="bad">Sorunlu</button><button class="chip" data-h="netcup">Netcup</button><button class="chip" data-h="hetzner">Hetzner</button></div><div class="grid" id="hl"></div></section>
<section id="v-install" hidden><h2 style="font-size:15px;margin:0 0 10px">Şablon: <span id="tsrc"></span></h2><div class="card" style="padding:0;margin-bottom:22px"><table><thead><tr><th>WordPress sitesi</th><th>Sunucu</th><th></th></tr></thead><tbody id="tl2"></tbody></table></div><h2 style="font-size:15px;margin:0 0 10px">WordPress kur</h2><div class="bar"><label class="search">⌕<input id="wq" placeholder="Ara"></label><button class="chip on" data-w="all">Tümü</button><button class="chip" data-w="netcup">Netcup</button><button class="chip" data-w="hetzner">Hetzner</button><button class="chip" data-w="empty">Boş</button></div><div class="card" style="padding:0"><table><thead><tr><th>Alan adı</th><th>Sunucu</th><th>Kök</th><th></th></tr></thead><tbody id="wl"></tbody></table></div></section>
<section id="v-rescue" hidden><div class="stats"><div class="stat"><span>Site</span><strong id="r-all">0</strong></div><div class="stat err"><span>Açılmıyor</span><strong id="r-down">0</strong></div><div class="stat warn"><span>Kurtarma modu</span><strong id="r-mode">0</strong></div><div class="stat warn"><span>24 sa hata</span><strong id="r-fat">0</strong></div></div><div class="card" style="padding:0"><table><thead><tr><th>Site</th><th>Sunucu</th><th>Durum</th><th>Son hata</th><th></th></tr></thead><tbody id="rl"></tbody></table></div><div class="card" id="rsite" hidden style="margin-top:14px"><div style="display:flex;align-items:center;gap:10px;flex-wrap:wrap;margin-bottom:12px"><h3 id="rst" style="margin:0;font-size:15px"></h3><span id="rhttp" class="tag"></span><span style="flex:1"></span><button class="icon" data-ro="disable_suspects">Şüphelileri kapat</button><button class="icon" data-ro="disable_last">Son etkinleştirileni kapat</button><button class="icon rm" data-ro="disable_all">Tüm eklentileri kapat</button><button class="icon" data-ro="restore_all">Eklentileri geri aç</button><button class="icon" data-ro="theme_default">Varsayılan tema</button><button class="icon" data-ro="clear_mode">Modu temizle</button></div><div id="rinfo"></div><h3 style="font-size:13px;margin:14px 0 8px;color:var(--fg-dim);text-transform:uppercase;letter-spacing:.05em">Etkin eklentiler</h3><div id="rplug"></div><h3 style="font-size:13px;margin:14px 0 8px;color:var(--fg-dim);text-transform:uppercase;letter-spacing:.05em">Günlük</h3><pre id="rlog"></pre></div></section>
<section id="v-backup" hidden><div class="stats"><div class="stat"><span>WordPress</span><strong id="b-all">0</strong></div><div class="stat"><span>Yedekli</span><strong id="b-has">0</strong></div><div class="stat warn"><span>Yedeksiz</span><strong id="b-none">0</strong></div><div class="stat"><span>Süren</span><strong id="b-run">0</strong></div></div><div class="bar"><label class="search">⌕<input id="bq" placeholder="Ara"></label><button class="chip on" data-b="all">Tümü</button><button class="chip" data-b="netcup">Netcup</button><button class="chip" data-b="hetzner">Hetzner</button><button class="chip" data-b="none">Yedeksiz</button></div><div class="card" style="padding:0"><table><thead><tr><th>Site</th><th>Sunucu</th><th>WP</th><th>Yedek</th><th>Son yedek</th><th></th></tr></thead><tbody id="bl"></tbody></table></div><div class="card" id="bsite" hidden style="margin-top:14px"><div style="display:flex;align-items:center;gap:10px;margin-bottom:10px"><h3 id="bst" style="margin:0;font-size:15px"></h3><span class="sp" style="flex:1"></span><button class="btn" id="bnew">Yedekle</button></div><table><thead><tr><th>Tarih</th><th>Tür</th><th>Bileşen</th><th>Boyut</th><th>Durum</th><th></th></tr></thead><tbody id="bbl"></tbody></table><pre id="blog" hidden style="margin-top:12px"></pre></div></section>
<section id="v-list" hidden>
<div class="stats"><div class="stat"><span>Site</span><strong id="s-sites">0</strong></div><div class="stat"><span>Arşiv</span><strong id="s-items">0</strong></div><div class="stat warn"><span>Güncel değil</span><strong id="s-old">0</strong></div><div class="stat err"><span>Farklı içerik</span><strong id="s-diff">0</strong></div></div>
<div class="bar"><label class="selall"><input type="checkbox" id="all"> Tümü</label><label class="search">⌕<input id="q" placeholder="Ara"></label>
<button class="chip on" data-f="all">Tümü</button><button class="chip" data-f="old">Güncel değil</button><button class="chip" data-f="diff">Farklı içerik</button><button class="chip" data-f="third">Üçüncü taraf</button><button class="chip" data-f="own">AGFO</button></div>
<div class="list" id="list"></div><div class="bulk" id="bulk" hidden><b id="bn">0 seçili</b><span class="sp"></span><button class="icon" id="bd">Dağıt</button><button class="icon rm" id="br">Kaldır</button><button class="icon" id="ba">Arşivle</button><button class="icon" id="bu" hidden>Arşivden çıkar</button><button class="icon" id="bc">Temizle</button></div></section>
<section id="v-upload" hidden><div class="drop" id="drop"><p style="font-size:16px;font-weight:600;margin:0 0 8px">ZIP bırakın</p><p class="dim" style="margin:0 0 16px">Eklenti ya da tema</p><label class="btn">Dosya seç<input type="file" id="zip" accept=".zip" hidden></label></div><div id="upout" style="margin-top:14px"></div></section>
<section id="v-jobs" hidden><div class="card" style="padding:0"><table><thead><tr><th>İş</th><th>Tür</th><th>Öğe</th><th>Sürüm</th><th>Durum</th><th>Başlangıç</th></tr></thead><tbody id="jl"></tbody></table></div><div class="card" id="jobcard" hidden style="margin-top:14px"><div style="display:flex;align-items:center;margin-bottom:10px"><h3 id="jobt" style="margin:0;font-size:15px"></h3></div><pre id="joblog"></pre></div></section>
</main></div>
<dialog id="dlg"><div class="dh"><h2 id="dt"></h2></div><div class="db" id="dbody"></div><div class="df"><button class="btn ghost" data-close>İptal</button><button class="btn" id="dok">Onayla</button></div></dialog>
<div class="toast" id="toast"></div>
<script>
const $=s=>document.querySelector(s),$$=s=>[...document.querySelectorAll(s)];let O=null,V='sites',F='all',JT=null,HD=null,HF='all',TD=null;const SEL=new Set();
const esc=s=>String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
function toast(m,e){const d=document.createElement('div');d.textContent=m;if(e)d.className='e';$('#toast').appendChild(d);setTimeout(()=>d.remove(),4200)}
async function api(p,o={}){o.headers=Object.assign({'X-DC':'1'},o.headers||{});const r=await fetch(p,o);if(r.status==401){const d=document.querySelector('#dlg');if(d.open)d.close();show(false);$('#lgerr').textContent='Oturum sona erdi, tekrar giriş yapın';throw new Error('Oturum sona erdi')}const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||r.status);return j}
function show(on){$('#login').hidden=on;$('#app').hidden=!on}
function view(v){if(v!==V)SEL.clear();V=v;$$('.nav').forEach(b=>b.classList.toggle('on',b.dataset.v==v));$('#v-list').hidden=!(v=='plugin'||v=='theme'||v=='archive');$('#v-upload').hidden=v!='upload';$('#v-jobs').hidden=v!='jobs';$('#v-sites').hidden=v!='sites';$('#v-install').hidden=v!='install';$('#v-backup').hidden=v!='backup';$('#v-rescue').hidden=v!='rescue';$('#scan').hidden=!(v=='plugin'||v=='theme'||v=='archive');$('#hre').hidden=!(v=='sites'||v=='install'||v=='backup'||v=='rescue');$('#hat').hidden=!(v=='sites'||v=='install'||v=='backup'||v=='rescue');$('#title').textContent={sites:'Siteler',install:'WP kur',backup:'Yedekler',rescue:'Kurtarma',plugin:'Eklentiler',theme:'Temalar',archive:'Arşiv',upload:'Yükle',jobs:'İşler'}[v];if(v=='sites'){sites();return}if(v=='install'){wpv();return}if(v=='backup'){bkv();return}if(v=='rescue'){rcv();return}$('#bd').hidden=$('#br').hidden=$('#ba').hidden=v=='archive';$('#bu').hidden=v!='archive';if(v=='jobs')jobs();else if(v!='upload')render()}
$$('.nav').forEach(b=>b.onclick=()=>view(b.dataset.v));
$$('[data-f]').forEach(c=>c.onclick=()=>{F=c.dataset.f;$$('[data-f]').forEach(x=>x.classList.toggle('on',x==c));render()});
$$('[data-h]').forEach(c=>c.onclick=()=>{HF=c.dataset.h;$$('[data-h]').forEach(x=>x.classList.toggle('on',x==c));drawSites()});$('#hq').oninput=()=>drawSites();
$('#q').oninput=()=>render();
async function load(){O=await api('/api/overview');$('#scanned').textContent=O.scanned_at?('Tarama '+O.scanned_at):'Tarama yok';$('#n-plugin').textContent=O.plugins.filter(r=>!r.archived).length;$('#n-theme').textContent=O.themes.filter(r=>!r.archived).length;$('#n-archive').textContent=O.plugins.concat(O.themes).filter(r=>r.archived).length;if(V=='plugin'||V=='theme'||V=='archive')render()}
function rows(){return V=='archive'?O.plugins.concat(O.themes).filter(r=>r.archived):(V=='theme'?O.themes:O.plugins).filter(r=>!r.archived)}
const K=r=>V=='archive'?r.kind+':'+r.slug:r.slug;
const KIND=r=>V=='archive'?r.kind:V;
function render(){if(!O)return;const R=rows(),q=$('#q').value.toLowerCase();
$('#s-sites').textContent=O.sites.length;$('#s-items').textContent=R.length;$('#s-old').textContent=R.filter(r=>r.sites.some(s=>s.state=='older')).length;$('#s-diff').textContent=R.filter(r=>r.sites.some(s=>s.state=='differs')).length;
const L=window.__L=R.filter(r=>(!q||r.slug.includes(q)||r.name.toLowerCase().includes(q))&&(F=='all'||(F=='old'&&r.sites.some(s=>s.state=='older'))||(F=='diff'&&r.sites.some(s=>s.state=='differs'))||(F=='third'&&!r.own)||(F=='own'&&r.own)||(F=='none'&&!r.sites.length)));
$('#list').innerHTML=L.length?L.map(r=>`<div class="row${SEL.has(K(r))?' picked':''}"><div class="ck"><input type="checkbox" class="pick" value="${esc(K(r))}" ${SEL.has(K(r))?'checked':''} aria-label="Seç"><div><h3>${esc(r.name)}</h3><div class="meta"><span>${esc(r.slug)}</span><span class="tag">${esc(r.latest_version||'—')}</span>${r.own?'':'<span class="tag third">Üçüncü taraf</span>'}${V=='archive'?`<span class="tag">${r.kind=='theme'?'Tema':'Eklenti'}</span><span class="tag">${r.archived_manual?'Elle arşivlendi':'Kurulu değil'}</span>`:''}${r.pending.length?'<span class="tag pend">Onay bekliyor</span>':''}</div></div></div><div class="pills">${r.sites.map(s=>`<span class="pill ${s.state}${V=='plugin'&&!s.active?' inactive':''}" title="${esc(s.site)} ${esc(s.version)}"><i></i>${esc(s.site)} <em>${esc(s.version)}</em>${s.active&&V=='theme'?' ★':''}</span>`).join('')||'<span class="dim">Kurulu değil</span>'}</div><div class="acts">${V=='archive'?(r.archived_manual?`<button class="icon" data-u="${esc(K(r))}">Arşivden çıkar</button>`:''):`<button class="icon" data-d="${esc(r.slug)}">Dağıt</button>${r.sites.length?`<button class="icon rm" data-r="${esc(r.slug)}">Kaldır</button>`:''}<button class="icon" data-a="${esc(r.slug)}">Arşivle</button>`}</div></div>`).join(''):'<div class="empty">Kayıt yok</div>';
$$('[data-d]').forEach(b=>b.onclick=()=>deployDlg(b.dataset.d));$$('[data-a]').forEach(b=>b.onclick=()=>archive([{kind:V,slug:b.dataset.a}],true));$$('[data-u]').forEach(b=>b.onclick=()=>{const [kind,slug]=b.dataset.u.split(':');archive([{kind,slug}],false)});$$('[data-r]').forEach(b=>b.onclick=()=>removeDlg(b.dataset.r));
$$('.pick').forEach(c=>c.onchange=()=>{c.checked?SEL.add(c.value):SEL.delete(c.value);c.closest('.row').classList.toggle('picked',c.checked);bulkBar()});bulkBar()}
function bulkBar(){const n=SEL.size;$('#bulk').hidden=!n;$('#bn').textContent=n+' seçili';const L=window.__L||[];$('#all').checked=L.length>0&&L.every(r=>SEL.has(K(r)))}
$('#all').onchange=e=>{(window.__L||[]).forEach(r=>e.target.checked?SEL.add(K(r)):SEL.delete(K(r)));render()};
async function archive(items,flag){try{const j=await api('/api/archive',{method:'POST',body:JSON.stringify({items,archived:flag})});SEL.clear();toast(j.count+(flag?' öğe arşivlendi':' öğe arşivden çıkarıldı'));await load()}catch(e){toast(e.message,1)}}
$('#ba').onclick=()=>{if(SEL.size)archive([...SEL].map(slug=>({kind:V,slug})),true)};
$('#bu').onclick=()=>{if(SEL.size)archive([...SEL].map(k=>{const [kind,slug]=k.split(':');return {kind,slug}}),false)};
$('#bc').onclick=()=>{SEL.clear();render()};
const BK='<label class="opt"><input type="checkbox" id="bk" checked> Yedek al</label>';
$('#bd').onclick=async()=>{if(!SEL.size)return;const items=rows().filter(r=>SEL.has(r.slug));dlg(items.length+' öğe · Dağıt','<p class="dim">Hesaplanıyor…</p>','Dağıt',false,()=>{});let total=0;const lines=[];
for(const r of items){try{const p=await api('/api/plan?kind='+V+'&slug='+encodeURIComponent(r.slug));total+=p.targets.length;lines.push(`<div class="tl">${esc(r.name)}<span class="r">${p.targets.length?esc(p.version_label)+' → '+p.targets.length+' site':'güncel'}${p.status!='approved'?' · onay bekliyor':''}</span></div>`)}catch(e){lines.push(`<div class="tl dim">${esc(r.name)}<span class="r">${esc(e.message)}</span></div>`)}}
$('#dbody').innerHTML=lines.join('')+BK;$('#dok').disabled=!total;$('#dok').onclick=async()=>{try{const j=await api('/api/bulk',{method:'POST',body:JSON.stringify({op:'deploy',kind:V,slugs:[...SEL],backup:$('#bk').checked})});$('#dlg').close();SEL.clear();toast('Toplu dağıtım başladı');view('jobs');openJob(j.job)}catch(e){toast(e.message,1)}}};
$('#br').onclick=()=>{if(!SEL.size)return;const all=rows().filter(r=>SEL.has(r.slug)),items=all.filter(r=>r.sites.length),skip=all.length-items.length;
if(!items.length){toast('Seçilenler hiçbir sitede kurulu değil',1);return}const sites=[...new Set(items.flatMap(r=>r.sites.map(s=>s.site)))].sort();
dlg(items.length+' öğe · Kaldır',`<div class="meta" style="margin-bottom:8px">${items.map(r=>`<span class="tag">${esc(r.slug)}</span>`).join('')}${skip?`<span class="tag pend">${skip} öğe kurulu değil, atlandı</span>`:''}</div>`+sites.map(s=>`<label class="tl"><input type="checkbox" class="rs" value="${esc(s)}"> ${esc(s)}<span class="r">${items.filter(r=>r.sites.some(x=>x.site==s)).length} öğe</span></label>`).join('')+BK+`<label class="tl" style="margin-top:8px"><input type="checkbox" id="rsure"> <b>Onaylıyorum</b></label>`,'Kaldır',true,async()=>{const ss=$$('.rs:checked').map(i=>i.value);if(!ss.length||!$('#rsure').checked){toast('Site ve onay seçin',1);return}try{const j=await api('/api/bulk',{method:'POST',body:JSON.stringify({op:'remove',kind:V,slugs:items.map(r=>r.slug),sites:ss,backup:$('#bk').checked})});$('#dlg').close();SEL.clear();toast('Toplu kaldırma başladı');view('jobs');openJob(j.job)}catch(e){toast(e.message,1)}})};
function dlg(title,body,okText,danger,onOk){$('#dt').textContent=title;$('#dbody').innerHTML=body;const ok=$('#dok');ok.textContent=okText;ok.className='btn'+(danger?' danger':'');ok.disabled=false;ok.onclick=onOk;$('#dlg').showModal()}
$$('[data-close]').forEach(b=>b.onclick=()=>$('#dlg').close());
async function deployDlg(slug,ver){const r=rows().find(x=>x.slug==slug);dlg(r.name+' · Dağıt','<p class="dim">Yükleniyor…</p>','Dağıt',false,()=>{});
const draw=async v=>{try{const p=await api('/api/plan?kind='+V+'&slug='+encodeURIComponent(slug)+'&version='+encodeURIComponent(v||''));
$('#dbody').innerHTML=`<div style="display:flex;gap:8px;align-items:center;margin-bottom:12px"><select id="pv">${r.versions.map(x=>`<option ${x==p.version?'selected':''}>${esc(x)}</option>`).join('')}</select>${p.status!='approved'?`<span class="tag pend">${esc(p.status)}</span><button class="icon" id="appr">Onayla</button>`:''}</div>`+(p.targets.map(t=>`<label class="tl"><input type="checkbox" class="tg" value="${esc(t.site)}" checked> ${esc(t.site)} ${t.site==O.canary?'<span class="tag pend">önce</span>':''}${t.active?'<span class="tag">aktif tema</span>':''}<span class="r">${esc(t.from)} → ${esc(p.version_label)}</span></label>`).join('')||'<p class="dim">Hedef yok</p>')+p.skipped.map(s=>`<div class="tl dim">${esc(s.site)}<span class="r">${esc(s.reason)}</span></div>`).join('')+BK;
$('#pv').onchange=e=>draw(e.target.value);const a=$('#appr');if(a)a.onclick=async()=>{await api('/api/status',{method:'POST',body:JSON.stringify({kind:V,slug,version:p.version,status:'approved'})});await load();draw(p.version)};
$('#dok').disabled=!p.targets.length||p.status!='approved';$('#dok').onclick=async()=>{const sites=$$('.tg:checked').map(i=>i.value);if(!sites.length)return;try{const j=await api('/api/deploy',{method:'POST',body:JSON.stringify({kind:V,slug,version:p.version,sites,backup:$('#bk').checked})});$('#dlg').close();toast('Dağıtım başladı');view('jobs');openJob(j.job)}catch(e){toast(e.message,1)}}}catch(e){$('#dbody').innerHTML=`<p style="color:var(--err)">${esc(e.message)}</p>`;$('#dok').disabled=true}};draw(ver)}
function removeDlg(slug){const r=rows().find(x=>x.slug==slug);
dlg(r.name+' · Kaldır',`<div class="meta" style="margin-bottom:8px"><span class="tag">Veritabanı korunur</span><span class="tag">Hata olursa geri konur</span></div>`+r.sites.map(s=>`<label class="tl"><input type="checkbox" class="rs" value="${esc(s.site)}"> ${esc(s.site)} ${s.active?(V=='theme'?'<span class="tag">aktif tema</span>':'<span class="tag">aktif</span>'):''}<span class="r">${esc(s.version)}</span></label>`).join('')+BK+`<label class="tl" style="margin-top:8px"><input type="checkbox" id="rsure"> <b>Onaylıyorum</b></label>`,'Kaldır',true,async()=>{const sites=$$('.rs:checked').map(i=>i.value);if(!sites.length||!$('#rsure').checked){toast('Site ve onay seçin',1);return}try{const j=await api('/api/remove',{method:'POST',body:JSON.stringify({kind:V,slug,sites,backup:$('#bk').checked})});$('#dlg').close();toast('Kaldırma başladı');view('jobs');openJob(j.job)}catch(e){toast(e.message,1)}})}
async function jobs(){const j=await api('/api/jobs');$('#jl').innerHTML=j.jobs.map(x=>`<tr><td><a href="#" data-j="${esc(x.id)}">${esc(x.id)}</a></td><td>${esc({deploy:'Dağıtım',remove:'Kaldırma',scan:'Tarama',template:'Şablon',mesh:'Mesh','bulk-deploy':'Toplu dağıtım','bulk-remove':'Toplu kaldırma'}[x.kind]||x.kind)}</td><td>${esc(x.slug||'')}${x.item_kind=='theme'?' <span class="tag">tema</span>':''}</td><td>${esc(x.version||'')}</td><td class="st-${esc(x.state)}">${esc({done:'Tamam',failed:'Başarısız',running:'Sürüyor',partial:'Hatalı bitti'}[x.state]||x.state)}</td><td class="dim">${esc(x.started)}</td></tr>`).join('')||'<tr><td colspan=6 class="dim">İş yok</td></tr>';$$('[data-j]').forEach(a=>a.onclick=e=>{e.preventDefault();openJob(a.dataset.j)})}
async function openJob(id){clearTimeout(JT);const j=await api('/api/job?id='+encodeURIComponent(id));$('#jobcard').hidden=false;$('#jobt').innerHTML=esc(id)+' · <span class="st-'+esc(j.state)+'">'+esc({done:'Tamam',failed:'Başarısız',running:'Sürüyor',partial:'Hatalı bitti'}[j.state]||j.state)+'</span>';const pre=$('#joblog');pre.textContent=(j.log||[]).join('\n');pre.scrollTop=pre.scrollHeight;if(j.state=='running')JT=setTimeout(()=>openJob(id),2000);else{jobs();load()}}

const GB=n=>n==null?'—':(n>=1e9?(n/1e9).toFixed(1)+' GB':(n/1e6).toFixed(0)+' MB');
async function sites(refresh){if(refresh){$('#hre').disabled=true;$('#hat').textContent='Kontrol ediliyor…'}try{HD=await api(refresh?'/api/health/refresh':'/api/health',refresh?{method:'POST',body:'{}'}:{});drawSites()}catch(e){toast(e.message,1)}finally{$('#hre').disabled=false}}
function drawSites(){if(!HD)return;$('#hat').textContent=HD.at?('Son kontrol '+HD.at):'';const S=HD.sites;$('#n-sites').textContent=S.length;$('#h-all').textContent=S.length;$('#h-err').textContent=S.filter(s=>s.level=='err').length;$('#h-warn').textContent=S.filter(s=>s.level=='warn').length;
$('#h-disk').textContent=Object.values(HD.disks).map(d=>d.label+' '+GB(d.free)).join(' · ')||'—';const q=$('#hq').value.toLowerCase();
const L=S.filter(s=>(!q||s.site.includes(q))&&(HF=='all'||(HF=='bad'&&s.level!='ok')||s.server==HF));
const err=Object.entries(HD.errors||{}).map(([k,v])=>`<div class="sc err"><h3>${esc(k)}</h3><div class="note">${esc(v)}</div></div>`).join('');
$('#hl').innerHTML=err+(L.map(s=>{const ssl=s.ssl_days==null?(s.ssl_error||'—'):s.ssl_days+' gün';const sc=s.ssl_error||(s.ssl_days!=null&&s.ssl_days<7)?'bad':(s.ssl_days!=null&&s.ssl_days<21?'mid':'');const hc=!s.http||s.http>=500||s.fatal_page?'bad':(s.http>=400?'mid':'');
return `<div class="sc ${s.level}"><h3><a href="https://${esc(s.site)}/" target="_blank" rel="noopener">${esc(s.site)}</a><span class="tag">${esc(s.server_label)}</span></h3><div class="kv"><div><span>HTTP</span><b class="${hc}">${s.http||'—'}${s.fatal_page?' · hata':''}</b></div><div><span>Yanıt</span><b class="${s.ms>3000?'mid':''}">${s.ms} ms</b></div><div><span>SSL</span><b class="${sc}">${esc(ssl)}</b></div><div><span>WordPress</span><b>${esc(s.wp||'—')}</b></div><div><span>PHP</span><b>${esc(s.php||'—')}</b></div><div><span>Disk</span><b>${GB(s.disk)}</b></div></div>${s.fatals_24h?`<div class="note">${s.fatals_24h} fatal (24 sa) · ${esc(s.last_fatal)}</div>`:''}<div class="acts"><a href="https://${esc(s.site)}/" target="_blank" rel="noopener">Site</a><a href="https://${esc(s.site)}/wp-admin/" target="_blank" rel="noopener">wp-admin</a></div></div>`}).join('')||'<div class="empty">Kayıt yok</div>')}
const DCU='__DCURL__',WPDC=s=>DCU+'/agfo/wordpress?d='+encodeURIComponent(s.domain)+'&host='+encodeURIComponent(s.server);let WD=null,WF='all',BD=null,BF='all',BS=null,BT=null;
const kb=n=>{n=+n||0;const u=['B','KB','MB','GB','TB'];let i=0;while(n>=1024&&i<4){n/=1024;i++}return (i?n.toFixed(1):n)+' '+u[i]};
const dt=x=>{if(!x)return '—';const d=new Date(x);return isNaN(d)?x:d.toLocaleString('tr-TR',{dateStyle:'short',timeStyle:'short'})};
const EMB=document.documentElement.classList.contains('embed');
async function wpv(){$('#hre').disabled=true;$('#hat').textContent='Okunuyor…';try{const [a,b]=await Promise.all([api('/api/wp/free'),api('/api/template')]);WD=a;TPL=b;$('#hat').textContent='';drawWp()}catch(e){toast(e.message,1)}finally{$('#hre').disabled=false}}
let TPL=null;const PARTS={theme:'Tema ve tema ayarları',pages:'Sayfalar',plugins:'Etkin eklentiler',mesh:'Mesh ve Fail-Safe'};
function drawTpl(){if(!TPL)return;$('#tsrc').textContent=TPL.source+(TPL.source_server?' · '+(TPL.source_server=='netcup'?'Netcup':'Hetzner'):'');const q=($('#wq').value||'').toLowerCase();const rows=TPL.targets.filter(r=>(WF=='all'||WF=='empty'||r.server==WF)&&(!q||r.domain.includes(q)));
$('#tl2').innerHTML=rows.map((r,i)=>`<tr><td><b>${esc(r.domain)}</b></td><td>${esc(r.server_label)}</td><td style="text-align:right"><button class="icon" data-ti="${i}">Şablonu uygula</button></td></tr>`).join('')||'<tr><td colspan="3" class="dim">WordPress sitesi yok</td></tr>';
$$('#tl2 [data-ti]').forEach(b=>b.onclick=()=>tplApply(rows[+b.dataset.ti]))}
function tplApply(r){dlg(r.domain+' · '+TPL.source+' şablonu',Object.entries(PARTS).map(([k,v])=>`<label class="tl"><input type="checkbox" class="tp" value="${k}" checked> ${v}</label>`).join('')+`<p class="dim" style="margin:10px 0 0">Aynı adlı tema ve eklentiler önce yedeklenir. Sayfalar eklenir, mevcutlar silinmez. Siteyi bozan eklenti kapatılır. Mesh ağa bağlanır ve hub listesine eklenir.${r.server=='netcup'?' Netcup: agfo-safeguard atlanır.':''}</p><label style="display:block;margin-top:12px;font-weight:600">Onay için alan adını yazın</label><input type="text" id="tcf" autocomplete="off" style="width:100%">`,'Uygula',true,async()=>{const parts=$$('.tp:checked').map(i=>i.value);if(!parts.length)return;if($('#tcf').value.trim()!==r.domain){toast('Alan adını aynen yazın',1);return}$('#dok').disabled=true;try{const j=await api('/api/template/apply',{method:'POST',body:JSON.stringify({site:r.domain,server:r.server,parts,confirm:r.domain})});$('#dlg').close();toast('Şablon uygulanıyor');view('jobs');openJob(j.job)}catch(e){$('#dok').disabled=false;toast(e.message,1)}})}
function drawWp(){const q=($('#wq').value||'').toLowerCase();const rows=(WD.rows||[]).filter(r=>(WF=='all'||r.server==WF||(WF=='empty'&&r.items==0))&&(!q||r.domain.includes(q)));
$('#wl').innerHTML=Object.entries(WD.errors||{}).map(([k,v])=>`<tr><td colspan="4" class="note">${esc(k)}: ${esc(v)}</td></tr>`).join('')+(rows.map(r=>`<tr><td><b>${esc(r.domain)}</b></td><td>${esc(r.server_label)}</td><td class="dim">${r.items==0?'boş':(r.items<0?'—':r.items+' öğe · arşive taşınır')}</td><td style="text-align:right"><a class="icon" style="display:inline-block" href="${esc(WPDC(r))}" target="${EMB?'_top':'_blank'}" rel="noopener">WordPress kur</a></td></tr>`).join('')||'<tr><td colspan="4" class="dim">WordPress kurulabilecek site yok</td></tr>');drawTpl()}
$('#wq').oninput=drawWp;$$('[data-w]').forEach(b=>b.onclick=()=>{WF=b.dataset.w;$$('[data-w]').forEach(x=>x.classList.toggle('on',x==b));drawWp()});
async function bkv(){$('#hre').disabled=true;$('#hat').textContent='Okunuyor…';try{BD=await api('/api/wpb/sites');$('#hat').textContent='';drawBk();if(BS)bkSite(BS.server,BS.domain)}catch(e){toast(e.message,1)}finally{$('#hre').disabled=false}}
function drawBk(){const all=BD.rows||[];$('#b-all').textContent=all.length;$('#b-has').textContent=all.filter(r=>r.count).length;$('#b-none').textContent=all.filter(r=>!r.count).length;$('#b-run').textContent=all.filter(r=>r.running).length;
const q=($('#bq').value||'').toLowerCase();const rows=all.filter(r=>(BF=='all'||r.server==BF||(BF=='none'&&!r.count))&&(!q||r.domain.includes(q)));
$('#bl').innerHTML=Object.entries(BD.errors||{}).map(([k,v])=>`<tr><td colspan="6" class="note">${esc(k)}: ${esc(v)}</td></tr>`).join('')+rows.map((r,i)=>`<tr><td><b>${esc(r.domain)}</b>${r.running?' <span class="tag pend">sürüyor</span>':''}</td><td>${esc(r.server_label)}</td><td>${esc(r.wordpress_version||'—')}</td><td>${r.count||'<span class="st-partial">yok</span>'}</td><td>${esc(dt(r.last))}</td><td style="text-align:right;white-space:nowrap"><button class="icon" data-bi="${i}" data-a="new">Yedekle</button> <button class="icon" data-bi="${i}" data-a="open">Yedekler</button></td></tr>`).join('');
$$('#bl [data-bi]').forEach(b=>b.onclick=()=>{const r=rows[+b.dataset.bi];if(b.dataset.a=='new')bkNew(r.server,r.domain);else bkSite(r.server,r.domain)})}
$('#bq').oninput=drawBk;$$('[data-b]').forEach(b=>b.onclick=()=>{BF=b.dataset.b;$$('[data-b]').forEach(x=>x.classList.toggle('on',x==b));drawBk()});
const COMP={files:'Dosyalar',database:'Veritabanı'};
function bkNew(server,domain){dlg(domain+' · Yedekle',`<label class="tl"><input type="checkbox" class="bc" value="files" checked> Dosyalar</label><label class="tl"><input type="checkbox" class="bc" value="database" checked> Veritabanı</label>`,'Yedekle',false,async()=>{const c=$$('.bc:checked').map(i=>i.value);if(!c.length)return;$('#dok').disabled=true;try{const j=await api('/api/wpb/create',{method:'POST',body:JSON.stringify({server,domain,components:c})});$('#dlg').close();toast('Yedek başladı');await bkSite(server,domain);bkJob(server,domain,j.id)}catch(e){$('#dok').disabled=false;toast(e.message,1)}})}
async function bkSite(server,domain){BS={server,domain};$('#bsite').hidden=false;$('#bst').textContent=domain+' · '+(server=='netcup'?'Netcup':'Hetzner');$('#bnew').onclick=()=>bkNew(server,domain);
try{const r=await api('/api/wpb/list?server='+encodeURIComponent(server)+'&domain='+encodeURIComponent(domain));const st=b=>{const j=(b.jobs||[]).slice(-1)[0];if(!j)return b.ready?'<span class="st-done">hazır</span>':'—';return '<span class="st-'+({done:'done',failed:'failed',running:'running'}[j.status])+'">'+({backup:'Yedek',restore:'Geri yükleme'}[j.op])+' · '+({done:'tamam',failed:'hata',running:'sürüyor'+(j.percent!=null?' %'+j.percent:'')}[j.status])+'</span>'};
$('#bbl').innerHTML=r.backups.map((b,i)=>`<tr><td>${esc(dt(b.created||b.id))}</td><td>${b.kind=='pre-restore'?'geri yükleme öncesi':'elle'}</td><td>${(b.components||[]).map(c=>COMP[c]||c).join(', ')}</td><td>${kb(b.size)}</td><td>${st(b)}</td><td style="text-align:right;white-space:nowrap"><button class="icon" data-bb="${i}" data-a="log">Günlük</button> ${b.ready?`<button class="icon rm" data-bb="${i}" data-a="restore">Geri yükle</button>`:''}</td></tr>`).join('')||'<tr><td colspan="6" class="dim">Yedek yok</td></tr>';
$$('#bbl [data-bb]').forEach(x=>x.onclick=()=>{const b=r.backups[+x.dataset.bb];if(x.dataset.a=='log')bkJob(server,domain,b.id);else bkRestore(server,domain,b)});
$('#bsite').scrollIntoView({behavior:'smooth',block:'start'})}catch(e){toast(e.message,1)}}
function bkRestore(server,domain,b){dlg(domain+' · Geri yükle',`<p class="dim" style="margin:0 0 8px">${esc(dt(b.created||b.id))} · önce şimdiki hal yedeklenir</p>`+(b.components||[]).map(c=>`<label class="tl"><input type="checkbox" class="rc" value="${esc(c)}" checked> ${esc(COMP[c]||c)}</label>`).join('')+`<label style="display:block;margin-top:12px;font-weight:600">Onay için RESTORE yazın</label><input type="text" id="rcf" autocomplete="off" style="width:100%">`,'Geri yükle',true,async()=>{const c=$$('.rc:checked').map(i=>i.value);if(!c.length||$('#rcf').value!=='RESTORE'){toast('RESTORE yazın',1);return}$('#dok').disabled=true;try{await api('/api/wpb/restore',{method:'POST',body:JSON.stringify({server,domain,id:b.id,components:c,confirm:'RESTORE'})});$('#dlg').close();toast('Geri yükleme başladı');bkJob(server,domain,b.id)}catch(e){$('#dok').disabled=false;toast(e.message,1)}})}
async function bkJob(server,domain,id){clearTimeout(BT);const pre=$('#blog');pre.hidden=false;try{const r=await api('/api/wpb/job?server='+encodeURIComponent(server)+'&domain='+encodeURIComponent(domain)+'&id='+encodeURIComponent(id));pre.textContent=(r.jobs||[]).map(j=>'== '+({backup:'Yedek',restore:'Geri yükleme'}[j.op])+' · '+({done:'tamam',failed:'hata (kod '+j.code+')',running:'sürüyor'}[j.status])+'\n'+(j.log||'')).join('\n\n')||'Günlük yok';pre.scrollTop=pre.scrollHeight;
if((r.jobs||[]).some(j=>j.status=='running'))BT=setTimeout(()=>bkJob(server,domain,id),3000);else if(BS&&BS.domain==domain)bkSite(server,domain)}catch(e){toast(e.message,1)}}

let RD=null,RS=null;
function rstate(r){if(!r.http||r.http>=500||r.fatal_page)return['Açılmıyor'+(r.http?' · '+r.http:''),'failed'];if(r.mode)return['Kurtarma modu','partial'];if(r.fatals24)return[r.fatals24+' hata (24 sa)','partial'];return['Sağlam','done']}
async function rcv(){$('#hre').disabled=true;$('#hat').textContent='Kontrol ediliyor…';try{RD=await api('/api/rec/sites?wait=1');$('#hat').textContent='';drawRc();if(RS)rcSite(RS.server,RS.site)}catch(e){toast(e.message,1)}finally{$('#hre').disabled=false}}
function drawRc(){const R=RD.rows||[];const down=R.filter(r=>!r.http||r.http>=500||r.fatal_page).length,mode=R.filter(r=>r.mode).length;$('#r-all').textContent=R.length;$('#r-down').textContent=down;$('#r-mode').textContent=mode;$('#r-fat').textContent=R.filter(r=>r.fatals24).length;const n=$('#n-rescue');n.hidden=!(down+mode);n.textContent=down+mode;
$('#rl').innerHTML=Object.entries(RD.errors||{}).map(([k,v])=>`<tr><td colspan="5" class="note">${esc(k)}: ${esc(v)}</td></tr>`).join('')+R.map((r,i)=>{const st=rstate(r);return `<tr><td><b>${esc(r.domain)}</b>${r.failsafe?'':' <span class="tag pend" title="Sitede Mesh/Fail-Safe yok">koruma yok</span>'}</td><td>${esc(r.server_label)}</td><td class="st-${st[1]}">${esc(st[0])}${r.mode?' <span class="dim">· '+esc(r.mode.type||'')+'</span>':''}</td><td class="dim" style="max-width:420px;word-break:break-word">${esc((r.last_fatal||'').replace(/^\[[^\]]*\]\s*/,'').slice(0,160))}</td><td style="text-align:right;white-space:nowrap">${r.failsafe?'':`<button class="icon" data-mi="${i}">Mesh kur</button> `}<button class="icon" data-ri="${i}">Aç</button></td></tr>`}).join('');
$$('#rl [data-ri]').forEach(b=>b.onclick=()=>{const r=R[+b.dataset.ri];rcSite(r.server,r.domain)});$$('#rl [data-mi]').forEach(b=>b.onclick=()=>meshGo(R[+b.dataset.mi]))}
function meshGo(r){dlg(r.domain+' · Mesh ve Fail-Safe',`<p style="margin:0">Mesh kurulur, ağa bağlanır ve Fail-Safe açılır.</p>`,'Kur',false,async()=>{$('#dok').disabled=true;try{const j=await api('/api/mesh/install',{method:'POST',body:JSON.stringify({site:r.domain,server:r.server})});$('#dlg').close();toast('Mesh kuruluyor');view('jobs');openJob(j.job)}catch(e){$('#dok').disabled=false;toast(e.message,1)}})}
async function rcSite(server,site){RS={server,site};$('#rsite').hidden=false;$('#rst').textContent=site+' · '+(server=='netcup'?'Netcup':'Hetzner');$('#rinfo').innerHTML='<p class="dim">Okunuyor…</p>';
try{const r=await api('/api/rec/status?server='+encodeURIComponent(server)+'&site='+encodeURIComponent(site));const st=rstate(r);$('#rhttp').textContent=(r.http||'yanıt yok')+' · '+r.ms+' ms';$('#rhttp').className='tag'+(st[1]=='failed'?' pend':'');
const d=r.decision||{},e=d.error||{};const sus=[d.best].concat(d.candidates||[]).filter(Boolean);
$('#rinfo').innerHTML=(r.mode?`<div class="note" style="color:var(--warn);background:var(--surface-2)">Kurtarma modu: ${esc(r.mode.type||'')}${r.mode.plugin?' · '+esc(r.mode.plugin):''} · ${esc(new Date((r.mode.time||0)*1000).toLocaleString('tr-TR'))}</div>`:'')+(e.message?`<div class="note" style="margin-top:8px">Son hata: ${esc(e.message)}<br><span class="dim">${esc(e.file||'')}:${esc(e.line||'')}</span></div>`:'')+(sus.length?`<div style="margin-top:8px">Şüpheliler: ${sus.map(c=>`<span class="tag pend">${esc(c.label||c.id)} · ${esc(c.score||'')}</span>`).join(' ')}</div>`:'')+(r.last_plugin&&r.last_plugin.plugin?`<div class="dim" style="margin-top:8px">Son etkinleştirilen: ${esc(r.last_plugin.plugin)}</div>`:'')+`<div class="dim" style="margin-top:8px">Tema: ${esc(r.theme||'—')}${r.backup?' · eklenti yedeği var':''}</div>`;
$('#rplug').innerHTML=(r.active||[]).map(p=>`<span class="pill"><i></i>${esc(p.split('/')[0])} <button class="icon rm" style="padding:2px 8px;margin-left:6px" data-rp="${esc(p)}">Kapat</button></span>`).join(' ')||'<span class="dim">Etkin eklenti yok</span>';
$$('#rplug [data-rp]').forEach(b=>b.onclick=()=>rcDo('deactivate',b.dataset.rp));
$('#rlog').textContent=(r.debug||[]).concat(['—'],r.log||[]).join('\n')||'Günlük yok';$('#rsite').scrollIntoView({behavior:'smooth',block:'start'})}catch(e){$('#rinfo').innerHTML=`<p style="color:var(--err)">${esc(e.message)}</p>`}}
const RO={disable_suspects:'Şüpheli eklentiler kapatılsın mı?',disable_last:'Son etkinleştirilen eklenti kapatılsın mı?',disable_all:'TÜM eklentiler kapatılsın mı? Liste yedeklenir, "Eklentileri geri aç" ile geri gelir.',restore_all:'Yedeklenen eklentiler geri açılsın mı?',theme_default:'Site varsayılan WordPress temasına geçsin mi?',clear_mode:'Kurtarma modu kaydı temizlensin mi?'};
async function rcDo(op,plugin){if(!RS)return;const msg=op=='deactivate'?plugin+' kapatılsın mı?':RO[op];dlg(RS.site+' · Kurtarma',`<p style="margin:0">${esc(msg)}</p>`,'Uygula',op=='disable_all'||op=='deactivate',async()=>{$('#dok').disabled=true;try{const r=await api('/api/rec/action',{method:'POST',body:JSON.stringify({server:RS.server,site:RS.site,op,plugin})});$('#dlg').close();toast((r.done||[]).join(' · ')+' · HTTP '+(r.http||'—'));rcSite(RS.server,RS.site)}catch(e){$('#dok').disabled=false;toast(e.message,1)}})}
$$('[data-ro]').forEach(b=>b.onclick=()=>rcDo(b.dataset.ro));
$('#hre').onclick=()=>V=='install'?wpv():V=='backup'?bkv():V=='rescue'?rcv():sites(true);
$('#scan').onclick=async()=>{$('#scan').disabled=true;try{const j=await api('/api/scan',{method:'POST',body:'{}'});toast('Tarama başladı');view('jobs');openJob(j.job)}catch(e){toast(e.message,1)}finally{$('#scan').disabled=false}};
async function upload(f){const o=$('#upout');o.innerHTML='<div class="card dim">Yükleniyor…</div>';try{const j=await api('/api/upload',{method:'POST',headers:{'X-Filename':encodeURIComponent(f.name)},body:f});o.innerHTML=`<div class="card"><b>${esc(j.name)}</b> <span class="tag">${esc(j.version)}</span> <span class="tag">${j.kind=='theme'?'Tema':'Eklenti'}</span> ${j.new?'':'<span class="tag pend">Arşivde vardı</span>'}<div style="margin-top:12px"><button class="btn" id="go">Dağıt</button></div></div>`;await load();$('#go').onclick=()=>{view(j.kind);deployDlg(j.slug,j.version)}}catch(e){o.innerHTML=`<div class="card" style="color:var(--err)">${esc(e.message)}</div>`}}
$('#zip').onchange=e=>{if(e.target.files[0])upload(e.target.files[0])};const dr=$('#drop');['dragover','dragenter'].forEach(t=>dr.addEventListener(t,e=>{e.preventDefault();dr.classList.add('over')}));['dragleave','drop'].forEach(t=>dr.addEventListener(t,e=>{e.preventDefault();dr.classList.remove('over')}));dr.addEventListener('drop',e=>{const f=e.dataTransfer.files[0];if(f)upload(f)});
$('#lg').onclick=async()=>{try{await api('/api/login',{method:'POST',body:JSON.stringify({password:$('#pw').value})});show(true);load();sites()}catch(e){$('#lgerr').textContent='Giriş başarısız'}};$('#pw').onkeydown=e=>{if(e.key=='Enter')$('#lg').click()};
api('/api/overview').then(o=>{O=o;show(true);load();sites()}).catch(()=>{show(false);$('#lgerr').textContent=''});
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    server_version = "AGFO-DeployCenter"
    sys_version = ""

    def log_message(self, fmt, *a):
        pass

    def ip(self):
        peer = self.client_address[0]
        # Behind the web server's reverse proxy (sites.agfo.net.tr) requests come from this host itself.
        if peer in ("127.0.0.1", "::1", "::ffff:127.0.0.1", self.server.server_address[0]):
            fwd = (self.headers.get("X-Forwarded-For") or "").split(",")[-1].strip()
            if fwd:
                return fwd
        return peer

    def send_json(self, code, obj, cookie=None):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        if cookie:
            self.send_header("Set-Cookie", cookie)
        self.end_headers()
        self.wfile.write(body)

    def session(self):
        raw = self.headers.get("Cookie", "")
        for part in raw.split(";"):
            k, _, v = part.strip().partition("=")
            if k == "agfo_dc" and v in SESSIONS and SESSIONS[v] > time.time():
                return v
        return None

    def new_session(self):
        sid = secrets.token_urlsafe(32)
        SESSIONS[sid] = time.time() + SESSION_TTL
        save_sessions()
        return "agfo_dc=%s; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=%d" % (sid, SESSION_TTL)

    def allowed_ip(self):
        c = cfg()
        if c.get("ts_only") and not personal_tailscale(self.ip(), c.get("ts_deny") or []):
            return False
        allow = c.get("allow_ips") or []
        return not allow or self.ip() in allow

    def refuse(self):
        """An address that may not use the panel gets the same answer as a wrong address."""
        body = b"Not Found\n"
        self.close_connection = True
        self.send_response(404)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if not self.allowed_ip():
            return self.refuse()
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            c = cfg()
            tok = (c.get("auth") or {}).get("login_token")
            cookie = None
            if q.get("token") and tok and (c.get("auth") or {}).get("token_login") and hmac.compare_digest(q["token"], tok):
                cookie = self.new_session()
                dc.audit("login", ip=self.ip(), via="token")
            dcu = str(cfg().get("dc_url") or "https://agfo.net.tr").rstrip("/")
            if not re.match(r"^https://[A-Za-z0-9.-]+(:[0-9]+)?$", dcu):
                dcu = "https://agfo.net.tr"
            body = PAGE.replace("__DCURL__", dcu).encode()
            self.send_response(302 if cookie else 200)
            if cookie:
                self.send_header("Set-Cookie", cookie)
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            # Embedding only by the panels listed in panel-config "frame_ancestors" (e.g. AGFO Domain Center).
            anc = [a for a in (cfg().get("frame_ancestors") or []) if isinstance(a, str) and a.startswith("https://") and " " not in a and ";" not in a]
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors " + (" ".join(anc) if anc else "'none'"))
            if not anc:
                self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)
            return
        if not self.session():
            return self.send_json(401, {"error": "auth"})
        try:
            if u.path == "/api/overview":
                return self.send_json(200, dc.overview())
            if u.path == "/api/health":
                return self.send_json(200, dc.health(False))
            if u.path == "/api/wpb/sites":
                return self.send_json(200, dc.wpb_sites())
            if u.path == "/api/rec/sites":
                return self.send_json(200, dc.rec_sites(refresh=q.get("refresh") == "1", wait=q.get("wait") == "1"))
            if u.path == "/api/rec/status":
                return self.send_json(200, dc.rec(q.get("server", ""), "rec_status", site=q.get("site", ""), **({"probe": False} if q.get("probe") == "0" else {})))
            if u.path == "/api/erisim" and isinstance(self, LocalH):
                return self.send_json(200, dc.pass_state())
            if u.path == "/api/uye" and isinstance(self, LocalH):
                return self.send_json(200, dc.uye_state())
            if u.path == "/api/lib" and isinstance(self, LocalH):
                return self.send_json(200, dc.lib_get(q["id"]) if q.get("id") else {"rows": dc.lib_list()})
            if u.path == "/api/snip" and isinstance(self, LocalH):
                return self.send_json(200, dc.snip(q.get("site", ""), "get" if q.get("id") else "list", q.get("id") or 0))
            if u.path == "/api/backups":
                return self.send_json(200, dc.backups(q.get("site", ""), q.get("slug", ""), q.get("kind", "plugin")))
            if u.path == "/api/guard":
                return self.send_json(200, dc.guard_sites())
            if u.path == "/api/template":
                return self.send_json(200, dc.template_info())
            if u.path == "/api/wp/free":
                return self.send_json(200, dc.wp_free())
            if u.path == "/api/wpb/list":
                return self.send_json(200, dc.wpb(q.get("server", ""), "wpb_list", domain=q.get("domain", "")))
            if u.path == "/api/wpb/job":
                return self.send_json(200, dc.wpb(q.get("server", ""), "wpb_job", domain=q.get("domain", ""), id=q.get("id", "")))
            if u.path == "/api/plan":
                p = dc.plan(q.get("slug", ""), q.get("version") or None, None, q.get("kind", "plugin"))
                p["status"] = p["entry"]["status"]
                p["version_label"] = p["entry"]["version"]
                p.pop("entry")
                return self.send_json(200, p)
            if u.path == "/api/jobs":
                rows = []
                if os.path.isdir(dc.JOBS):
                    for f in sorted(os.listdir(dc.JOBS), reverse=True)[:50]:
                        j = dc.jload(os.path.join(dc.JOBS, f), {})
                        rows.append({k: j.get(k) for k in ("id", "kind", "item_kind", "slug", "version", "state", "started")})
                return self.send_json(200, {"jobs": rows})
            if u.path == "/api/job":
                jid = q.get("id", "")
                if not jid.replace("-", "").isalnum():
                    raise ValueError("id")
                return self.send_json(200, dc.jload(os.path.join(dc.JOBS, jid + ".json"), {"state": "?", "log": []}))
        except Exception as exc:
            return self.send_json(400, {"error": str(exc)[:300]})
        self.send_json(404, {"error": "yok"})

    def do_POST(self):
        if not self.allowed_ip():
            return self.refuse()
        if self.headers.get("X-DC") != "1":
            return self.send_json(403, {"error": "csrf"})
        origin = self.headers.get("Origin")
        host = self.headers.get("Host", "")
        if origin and urlsplit(origin).netloc != host:
            return self.send_json(403, {"error": "origin"})
        n = int(self.headers.get("Content-Length") or 0)
        if n > 160 * 1024 * 1024:
            return self.send_json(413, {"error": "büyük"})
        body = self.rfile.read(n) if n else b""
        path = urlsplit(self.path).path
        if path == "/api/login":
            ip = self.ip()
            fails = [t for t in FAILS.get(ip, []) if t > time.time() - 900]
            if len(fails) >= 8:
                return self.send_json(429, {"error": "kilit"})
            c = cfg()
            try:
                pw = json.loads(body or b"{}").get("password", "")
            except ValueError:
                pw = ""
            if c.get("salt") and hmac.compare_digest(pbkdf(pw, c["salt"]), c.get("password_hash", "")):
                FAILS.pop(ip, None)
                dc.audit("login", ip=ip, via="password")
                return self.send_json(200, {"ok": True}, cookie=self.new_session())
            fails.append(time.time())
            FAILS[ip] = fails
            return self.send_json(401, {"error": "auth"})
        if not self.session():
            return self.send_json(401, {"error": "auth"})
        actor = "panel@" + self.ip()
        try:
            if path == "/api/upload":
                from urllib.parse import unquote
                res = dc.upload(body, unquote(self.headers.get("X-Filename", "upload.zip")), "panel")
                res.pop("entry", None)
                return self.send_json(200, res)
            data = json.loads(body or b"{}")
            if path == "/api/rec/action":
                return self.send_json(200, dc.rec(str(data.get("server", "")), "rec_action", site=data.get("site"),
                                                  op=data.get("op"), plugin=data.get("plugin") or ""))
            if path == "/api/guard/set":
                return self.send_json(200, dc.guard_set(str(data.get("server", "")), str(data.get("site", "")), str(data.get("op", "")), actor=actor))
            if path == "/api/mesh/install":
                target, tserver = str(data.get("site", "")), str(data.get("server", ""))
                job = dc.new_job("mesh", slug=dc.MESH, version=target, actor=actor, item_kind="site")

                def mtask():
                    try:
                        dc.mesh_install(target, tserver, job, actor=actor)
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                        dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("mesh", mtask):
                    raise busy(job)
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/template/apply":
                target, parts, tserver = str(data.get("site", "")), data.get("parts") or [], str(data.get("server", ""))
                if data.get("confirm") != target:
                    raise ValueError("Onay için alan adını yazın")
                job = dc.new_job("template", slug=dc.template_site(), version=target, actor=actor, item_kind="site")

                def task():
                    try:
                        dc.apply_template(target, tserver, parts, job, actor=actor)
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                        dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("template", task):
                    raise busy(job)
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/wpb/create":
                return self.send_json(200, dc.wpb(str(data.get("server", "")), "wpb_create", domain=data.get("domain"),
                                                  components=data.get("components") or []))
            if path == "/api/wpb/restore":
                return self.send_json(200, dc.wpb(str(data.get("server", "")), "wpb_restore", domain=data.get("domain"),
                                                  id=data.get("id"), components=data.get("components") or [], confirm=data.get("confirm")))
            if path == "/api/health/refresh":
                return self.send_json(200, dc.health(True))
            if path == "/api/scan":
                job = dc.new_job("scan")

                def task():
                    try:
                        inv = dc.scan(log=lambda m: dc.job_log(job, m), job=job)
                        job["state"] = "done" if not inv["errors"] else "failed"
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                    dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("scan", task):
                    raise busy(job)
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/deploy":
                slug, ver, sites = data.get("slug"), data.get("version"), data.get("sites") or None
                kind = data.get("kind", "plugin")
                dc.plan(slug, ver, sites, kind)  # validate before queueing
                job = dc.new_job("deploy", slug=slug, version=ver, actor=actor, item_kind=kind)

                def task():
                    try:
                        dc.deploy(slug, ver, sites, actor=actor, log=lambda m: None, job=job, kind=kind, backup=data.get("backup", True) is not False)
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                        dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("deploy", task):
                    raise busy(job)
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/remove":
                slug, sites, kind = data.get("slug"), data.get("sites") or [], data.get("kind", "plugin")
                if not sites or not isinstance(sites, list):
                    raise ValueError("site seçilmedi")
                job = dc.new_job("remove", slug=slug, actor=actor, item_kind=kind)

                def task():
                    try:
                        dc.remove(slug, sites, kind, actor=actor, log=lambda m: None, job=job, backup=data.get("backup", True) is not False)
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                        dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("remove", task):
                    raise busy(job)
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/bulk":
                op, kind = data.get("op"), data.get("kind", "plugin")
                slugs = [x for x in (data.get("slugs") or []) if isinstance(x, str) and dc.SLUG_RE.match(x)]
                sites = data.get("sites") or None
                if not slugs:
                    raise ValueError("öğe seçilmedi")
                if op == "remove" and not sites:
                    raise ValueError("site seçilmedi")
                job = dc.new_job("bulk-" + str(op), slug="%d öğe" % len(slugs), actor=actor, item_kind=kind)

                def task():
                    try:
                        dc.bulk(op, slugs, kind, sites, data.get("backup", True) is not False, actor=actor, log=lambda m: None, job=job,
                                inactive_only=bool(data.get("inactive_only")))
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                        dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("bulk", task):
                    raise busy(job)
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/update" and isinstance(self, LocalH):
                items = dc.check_updates(data.get("items"))
                job = dc.new_job("update", slug=items[0]["slug"] if len(items) == 1 else "%d öğe" % len(items), actor=actor, item_kind=items[0]["kind"])
                if not run_bg("update", lambda: dc.update_many(items, job, actor=actor, log=lambda m: None)):
                    raise busy(job)
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/mesh-auto" and isinstance(self, LocalH):
                if data.get("on") not in (True, False):
                    raise ValueError("işlem geçersiz")
                return self.send_json(200, dc.mesh_auto("on" if data["on"] else "off", actor))
            if path == "/api/archive":
                items = data.get("items") or []
                done = 0
                for kind in ("plugin", "theme"):
                    slugs = [x.get("slug") for x in items if isinstance(x, dict) and x.get("kind", "plugin") == kind and dc.SLUG_RE.match(str(x.get("slug", "")))]
                    if slugs:
                        done += len(dc.set_archived(slugs, kind, data.get("archived", True) is not False))
                return self.send_json(200, {"ok": True, "count": done})
            if path == "/api/erisim" and isinstance(self, LocalH):
                return self.send_json(200, dc.pass_block(str(data.get("id") or ""), data.get("on") is True, actor))
            if path == "/api/uye" and isinstance(self, LocalH):
                return self.send_json(200, dc.uye_do(data, actor))
            if path == "/api/lib" and isinstance(self, LocalH):
                return self.send_json(200, dc.lib_delete(data.get("id"), actor) if data.get("op") == "delete" else dc.lib_put(data, actor))
            if path == "/api/snip" and isinstance(self, LocalH):
                if data.get("op") not in ("save", "toggle", "trash"):
                    raise ValueError("işlem geçersiz")
                return self.send_json(200, dc.snip(str(data.get("site", "")), data["op"], data.get("id") or 0, data.get("active"),
                                                   {k: data.get(k) for k in ("title", "code", "base", "location", "priority")} if data["op"] == "save" else None, actor))
            if path == "/api/main-sites":
                return self.send_json(200, dc.save_main_sites(data.get("items"), self.ip()))
            if path == "/api/status":
                dc.set_status(data.get("slug"), data.get("version"), data.get("status"), data.get("kind", "plugin"))
                return self.send_json(200, {"ok": True})
            if path == "/api/rollback":
                return self.send_json(200, dc.rollback(data.get("slug"), data.get("site"), data.get("backup"), actor=actor, kind=data.get("kind", "plugin"), activate=bool(data.get("activate"))))
        except Exception as exc:
            return self.send_json(400, {"error": str(exc)[:300]})
        self.send_json(404, {"error": "yok"})



class PanelServer(ThreadingHTTPServer):
    daemon_threads = True

    def finish_request(self, request, client_address):
        # TLS handshake in the connection's own thread, 10 s limit: a silent client must not block accept().
        if isinstance(request, ssl.SSLSocket):
            try:
                request.settimeout(10)
                request.do_handshake()
                request.settimeout(None)
            except (OSError, ValueError):
                return
        super().finish_request(request, client_address)


class LocalH(H):
    """2.6.0: loopback API for AGFO Panel (Filament). Bearer key instead of a browser session; listed paths only."""
    GET_OK = {"/api/guard", "/api/health", "/api/rec/sites", "/api/rec/status", "/api/jobs", "/api/job",
              "/api/overview", "/api/plan", "/api/backups", "/api/snip", "/api/lib", "/api/uye", "/api/erisim",
              "/api/template", "/api/wp/free", "/api/wpb/sites", "/api/wpb/list", "/api/wpb/job"}
    POST_OK = {"/api/guard/set", "/api/rec/action", "/api/health/refresh", "/api/scan",
               "/api/deploy", "/api/bulk", "/api/remove", "/api/rollback", "/api/status", "/api/main-sites", "/api/snip", "/api/lib", "/api/uye", "/api/erisim", "/api/update", "/api/mesh-auto",
               "/api/upload", "/api/archive", "/api/template/apply", "/api/mesh/install", "/api/wpb/create", "/api/wpb/restore"}

    def ip(self):
        return "agfo-panel"

    def allowed_ip(self):
        return self.client_address[0] == "127.0.0.1"

    def session(self):
        want = str((cfg().get("local_api") or {}).get("key_sha256") or "")
        kind, _, key = (self.headers.get("Authorization") or "").partition(" ")
        got = hashlib.sha256(key.strip().encode("utf-8", "replace")).hexdigest()
        return "local" if want and kind == "Bearer" and hmac.compare_digest(got, want) else None

    def do_GET(self):
        if urlsplit(self.path).path not in self.GET_OK:
            return self.send_json(404, {"error": "yok"})
        return super().do_GET()

    def do_POST(self):
        # A page in someone's browser must never drive this port.
        if self.headers.get("Origin") or urlsplit(self.path).path not in self.POST_OK:
            return self.send_json(404, {"error": "yok"})
        if not self.session():
            return self.send_json(401, {"error": "auth"})
        return super().do_POST()


def serve_local(c):
    la = c.get("local_api") or {}
    if not la.get("key_sha256"):
        return
    srv = ThreadingHTTPServer(("127.0.0.1", int(la.get("port", 18829))), LocalH)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()


def daily_scan():
    """2.6.0: refresh the plugin inventory and site health once a day."""
    def task():
        dc.scan(log=lambda m: None)
        dc.health(True)
    time.sleep(120)
    while True:
        wait = 600
        if dc.scan_due():
            run_bg("daily_scan", task)
            wait = 3600  # a failing scan is retried hourly, not in a loop
        time.sleep(wait)


def serve():
    load_sessions()
    dc.close_stale_jobs()
    c = cfg()
    serve_local(c)
    threading.Thread(target=daily_scan, daemon=True).start()
    threading.Thread(target=dc.pass_loop, daemon=True).start()
    srv = PanelServer((c.get("bind", "0.0.0.0"), int(c.get("port", 8829))), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(c["cert"], c["key"])
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    srv.serve_forever()
