"""AGFO Deploy Center web panel (HTTPS, light theme). Python 3.8+ stdlib only."""
import base64
import hashlib
import hmac
import json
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
SESSIONS = {}
FAILS = {}
SESSION_TTL = 8 * 3600
BUSY = threading.Lock()


def cfg():
    return dc.jload(PANEL_CFG, {})


def pbkdf(password, salt):
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 200000).hex()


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
<title>AGFO Deploy Center</title><style>
:root{color-scheme:light;--bg:#f5f7fa;--surface:#fff;--surface-2:#eef2f7;--line:#d9e0ea;--fg:#1f2933;--fg-dim:#52606d;--accent:#1d4ed8;--ok:#15803d;--warn:#b45309;--err:#b91c1c}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--fg);font:14px/1.5 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif}
a{color:var(--accent);text-decoration:none}a:hover{color:#1e40af}
header{display:flex;align-items:center;gap:16px;padding:10px 26px;background:var(--surface);border-bottom:1px solid var(--line)}
header h1{font-size:16px;margin:0}nav button{background:none;border:0;padding:6px 10px;border-radius:6px;cursor:pointer;color:var(--fg-dim);font:inherit}
nav button.on{background:var(--surface-2);color:var(--fg);font-weight:600}
main{padding:26px;max-width:1400px;margin:auto}.card{background:var(--surface);border:1px solid var(--line);border-radius:10px;padding:16px;margin-bottom:16px}
table{border-collapse:collapse;width:100%}th,td{text-align:left;padding:6px 10px;border-bottom:1px solid var(--line);vertical-align:top}th{color:var(--fg-dim);font-weight:600;font-size:12px}
.b{display:inline-block;padding:1px 7px;border-radius:10px;font-size:12px;margin:1px 2px;background:var(--surface-2)}
.current{color:var(--ok)}.older{color:var(--warn);font-weight:600}.newer{color:var(--accent)}.differs{color:var(--err)}.unknown{color:var(--fg-dim)}
.btn{background:var(--accent);color:#fff;border:0;border-radius:6px;padding:6px 12px;cursor:pointer;font:inherit}.btn:hover{background:#1e40af}.btn:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
.btn.sec{background:var(--surface-2);color:var(--fg)}.btn.sec:hover{background:var(--line)}.btn:disabled{opacity:.5;cursor:default}
input,select{font:inherit;padding:5px 8px;border:1px solid var(--line);border-radius:6px;background:#fff}
pre{background:var(--surface-2);padding:10px;border-radius:6px;white-space:pre-wrap;font:12px/1.5 ui-monospace,Menlo,Consolas,monospace;max-height:480px;overflow:auto}
.ok{color:var(--ok)}.err{color:var(--err)}.warn{color:var(--warn)}.dim{color:var(--fg-dim)}.row{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
#login{max-width:340px;margin:110px auto}
</style></head><body>
<div id="login" class="card" hidden><h2>AGFO Deploy Center</h2><div class="row"><input id="pw" type="password" placeholder="Şifre"><button class="btn" id="lg">Giriş</button></div><p id="lgerr" class="err"></p></div>
<div id="app" hidden><header><h1>AGFO Deploy Center</h1><nav><button data-v="plugins" class="on">Eklentiler</button><button data-v="upload">Yükle</button><button data-v="jobs">İşler</button></nav><span class="dim" id="scanned"></span><span style="flex:1"></span><button class="btn sec" id="scan">Tara</button></header>
<main><section id="v-plugins"><div class="card"><div class="row"><input id="q" placeholder="Ara"><label><input type="checkbox" id="onlyold"> Güncel olmayanlar</label></div></div><div class="card"><table><thead><tr><th>Eklenti</th><th>Arşiv</th><th>Siteler</th><th></th></tr></thead><tbody id="pl"></tbody></table></div></section>
<section id="v-upload" hidden><div class="card"><div class="row"><input type="file" id="zip" accept=".zip"><button class="btn" id="up">Yükle</button></div><pre id="upout" hidden></pre></div></section>
<section id="v-jobs" hidden><div class="card"><table><thead><tr><th>İş</th><th>Eklenti</th><th>Sürüm</th><th>Durum</th><th>Başlangıç</th></tr></thead><tbody id="jl"></tbody></table></div><div class="card" id="jobcard" hidden><h3 id="jobt"></h3><pre id="joblog"></pre></div></section>
<section id="v-plan" hidden><div class="card"><h3 id="plt"></h3><div class="row"><select id="plv"></select><button class="btn sec" id="plr">Yenile</button></div><table><tbody id="plb"></tbody></table><p class="row"><button class="btn" id="pldo">Dağıt</button><button class="btn sec" data-back>Geri</button></p></div></section>
</main></div>
<script>
const $=s=>document.querySelector(s);let O=null,CUR=null,JT=null;
async function api(p,opt={}){opt.headers=Object.assign({'X-DC':'1'},opt.headers||{});const r=await fetch(p,opt);if(r.status==401){show(false);throw new Error('auth')}const j=await r.json();if(!r.ok||j.error)throw new Error(j.error||r.status);return j}
function show(on){$('#login').hidden=on;$('#app').hidden=!on}
function esc(s){return String(s??'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function view(v){document.querySelectorAll('main>section').forEach(s=>s.hidden=s.id!='v-'+v);document.querySelectorAll('nav button').forEach(b=>b.classList.toggle('on',b.dataset.v==v));if(v=='jobs')jobs()}
document.querySelectorAll('nav button').forEach(b=>b.onclick=()=>view(b.dataset.v));document.querySelectorAll('[data-back]').forEach(b=>b.onclick=()=>view('plugins'));
async function load(){O=await api('/api/overview');$('#scanned').textContent=O.scanned_at?('Tarama: '+O.scanned_at):'Tarama yok';if(Object.keys(O.errors||{}).length)$('#scanned').textContent+=' · hata: '+Object.keys(O.errors).join(', ');render()}
function render(){const q=$('#q').value.toLowerCase(),old=$('#onlyold').checked;$('#pl').innerHTML=O.plugins.filter(p=>(!q||p.slug.includes(q)||p.name.toLowerCase().includes(q))&&(!old||p.sites.some(s=>s.state=='older'))).map(p=>`<tr><td><b>${esc(p.name)}</b><br><span class="dim">${esc(p.slug)}</span></td><td>${esc(p.latest_version||'—')}${p.pending.length?`<br><span class="warn">bekleyen: ${p.pending.map(esc).join(', ')}</span>`:''}</td><td>${p.sites.map(s=>`<span class="b ${s.state}" title="${esc(s.site)}">${esc(s.site)} ${esc(s.version)}</span>`).join('')}</td><td><button class="btn sec" data-p="${esc(p.slug)}">Dağıt</button></td></tr>`).join('');document.querySelectorAll('[data-p]').forEach(b=>b.onclick=()=>openPlan(b.dataset.p))}
$('#q').oninput=render;$('#onlyold').onchange=render;
async function openPlan(slug,ver){CUR=O.plugins.find(p=>p.slug==slug);$('#plt').textContent=CUR.name+' ('+slug+')';$('#plv').innerHTML=CUR.versions.map(v=>`<option ${v==(ver||CUR.latest)?'selected':''}>${esc(v)}</option>`).join('');view('plan');await plan()}
async function plan(){const v=$('#plv').value;$('#plb').innerHTML='<tr><td class="dim">…</td></tr>';try{const p=await api('/api/plan?slug='+encodeURIComponent(CUR.slug)+'&version='+encodeURIComponent(v));const st=p.status;$('#plb').innerHTML=(st!='approved'?`<tr><td colspan=3 class="warn">Durum: ${esc(st)} <button class="btn sec" id="appr">Onayla</button></td></tr>`:'')+p.targets.map((t,i)=>`<tr><td><label><input type="checkbox" class="tg" value="${esc(t.site)}" checked> ${esc(t.site)}</label>${t.site==O.canary?' <span class="b">önce</span>':''}</td><td class="dim">${esc(t.server)}</td><td>${esc(t.from)} → ${esc(p.version_label)}</td></tr>`).join('')+p.skipped.map(s=>`<tr class="dim"><td>${esc(s.site)}</td><td></td><td>${esc(s.reason)}</td></tr>`).join('');$('#pldo').disabled=!p.targets.length||st!='approved';const a=$('#appr');if(a)a.onclick=async()=>{await api('/api/status',{method:'POST',body:JSON.stringify({slug:CUR.slug,version:v,status:'approved'})});await load();plan()}}catch(e){$('#plb').innerHTML=`<tr><td class="err">${esc(e.message)}</td></tr>`;$('#pldo').disabled=true}}
$('#plv').onchange=plan;$('#plr').onclick=plan;
$('#pldo').onclick=async()=>{const sites=[...document.querySelectorAll('.tg:checked')].map(i=>i.value);if(!sites.length)return;if(!confirm(sites.length+' siteye dağıtılsın mı?'))return;try{const j=await api('/api/deploy',{method:'POST',body:JSON.stringify({slug:CUR.slug,version:$('#plv').value,sites})});view('jobs');openJob(j.job)}catch(e){alert(e.message)}};
async function jobs(){const j=await api('/api/jobs');$('#jl').innerHTML=j.jobs.map(x=>`<tr><td><a href="#" data-j="${esc(x.id)}">${esc(x.id)}</a></td><td>${esc(x.slug||x.kind)}</td><td>${esc(x.version||'')}</td><td class="${x.state=='done'?'ok':x.state=='failed'?'err':'warn'}">${esc(x.state)}</td><td>${esc(x.started)}</td></tr>`).join('');document.querySelectorAll('[data-j]').forEach(a=>a.onclick=e=>{e.preventDefault();openJob(a.dataset.j)})}
async function openJob(id){clearTimeout(JT);const j=await api('/api/job?id='+encodeURIComponent(id));$('#jobcard').hidden=false;$('#jobt').textContent=id+' · '+j.state;$('#joblog').textContent=j.log.join('\n');if(j.state=='running')JT=setTimeout(()=>openJob(id),2000);else{jobs();load()}}
$('#scan').onclick=async()=>{$('#scan').disabled=true;try{const j=await api('/api/scan',{method:'POST',body:'{}'});view('jobs');openJob(j.job)}catch(e){alert(e.message)}finally{$('#scan').disabled=false}};
$('#up').onclick=async()=>{const f=$('#zip').files[0];if(!f)return;$('#up').disabled=true;const o=$('#upout');o.hidden=false;o.textContent='Yükleniyor…';try{const j=await api('/api/upload',{method:'POST',headers:{'X-Filename':encodeURIComponent(f.name)},body:f});o.textContent=JSON.stringify(j,null,2);await load();openPlan(j.slug,j.version)}catch(e){o.textContent='Hata: '+e.message}finally{$('#up').disabled=false}};
$('#lg').onclick=async()=>{try{await api('/api/login',{method:'POST',body:JSON.stringify({password:$('#pw').value})});show(true);load()}catch(e){$('#lgerr').textContent='Giriş başarısız'}};$('#pw').onkeydown=e=>{if(e.key=='Enter')$('#lg').click()};
api('/api/overview').then(o=>{O=o;show(true);load()}).catch(()=>show(false));
</script></body></html>"""


class H(BaseHTTPRequestHandler):
    server_version = "AGFO-DeployCenter"
    sys_version = ""

    def log_message(self, fmt, *a):
        pass

    def ip(self):
        return self.client_address[0]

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
        return "agfo_dc=%s; Path=/; Secure; HttpOnly; SameSite=Strict; Max-Age=%d" % (sid, SESSION_TTL)

    def allowed_ip(self):
        allow = cfg().get("allow_ips") or []
        return not allow or self.ip() in allow

    def do_GET(self):
        if not self.allowed_ip():
            return self.send_json(403, {"error": "ip"})
        u = urlsplit(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            c = cfg()
            tok = (c.get("auth") or {}).get("login_token")
            cookie = None
            if q.get("token") and tok and (c.get("auth") or {}).get("token_login") and hmac.compare_digest(q["token"], tok):
                cookie = self.new_session()
                dc.audit("login", ip=self.ip(), via="token")
            body = PAGE.encode()
            self.send_response(302 if cookie else 200)
            if cookie:
                self.send_header("Set-Cookie", cookie)
                self.send_header("Location", "/")
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; frame-ancestors 'none'")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(body)
            return
        if not self.session():
            return self.send_json(401, {"error": "auth"})
        try:
            if u.path == "/api/overview":
                return self.send_json(200, dc.overview())
            if u.path == "/api/plan":
                p = dc.plan(q.get("slug", ""), q.get("version") or None)
                p["status"] = p["entry"]["status"]
                p["version_label"] = p["entry"]["version"]
                p.pop("entry")
                return self.send_json(200, p)
            if u.path == "/api/jobs":
                rows = []
                if os.path.isdir(dc.JOBS):
                    for f in sorted(os.listdir(dc.JOBS), reverse=True)[:50]:
                        j = dc.jload(os.path.join(dc.JOBS, f), {})
                        rows.append({k: j.get(k) for k in ("id", "kind", "slug", "version", "state", "started")})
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
            return self.send_json(403, {"error": "ip"})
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
            if path == "/api/scan":
                job = dc.new_job("scan")

                def task():
                    try:
                        inv = dc.scan(log=lambda m: dc.job_log(job, m))
                        job["state"] = "done" if not inv["errors"] else "failed"
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                    dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("scan", task):
                    raise ValueError("başka bir iş çalışıyor")
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/deploy":
                slug, ver, sites = data.get("slug"), data.get("version"), data.get("sites") or None
                dc.plan(slug, ver, sites)  # validate before queueing
                job = dc.new_job("deploy", slug=slug, version=ver, actor=actor)

                def task():
                    try:
                        dc.deploy(slug, ver, sites, actor=actor, log=lambda m: None, job=job)
                    except Exception as exc:
                        dc.job_log(job, "HATA: %s" % exc)
                        job["state"] = "failed"
                        dc.jsave(os.path.join(dc.JOBS, job["id"] + ".json"), job)
                if not run_bg("deploy", task):
                    raise ValueError("başka bir iş çalışıyor")
                return self.send_json(200, {"job": job["id"]})
            if path == "/api/status":
                dc.set_status(data.get("slug"), data.get("version"), data.get("status"))
                return self.send_json(200, {"ok": True})
            if path == "/api/rollback":
                return self.send_json(200, dc.rollback(data.get("slug"), data.get("site"), data.get("backup"), actor=actor))
        except Exception as exc:
            return self.send_json(400, {"error": str(exc)[:300]})
        self.send_json(404, {"error": "yok"})


def serve():
    c = cfg()
    srv = ThreadingHTTPServer((c.get("bind", "0.0.0.0"), int(c.get("port", 8829))), H)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(c["cert"], c["key"])
    srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
    srv.serve_forever()
