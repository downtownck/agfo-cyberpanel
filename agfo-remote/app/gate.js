// AGFO Remote giris gecidi.
// CyberPanel ve Domain Center menulerindeki sabit token'li linki dogrular,
// her tiklamada MeshCentral icin 60 dakikalik, TEK KULLANIMLIK bir giris jetonu
// uretir ve panele yonlendirir. Yalnizca Node.js cekirdek modulleri.
'use strict';
const fs = require('fs');
const https = require('https');
const net = require('net');
const tls = require('tls');
const crypto = require('crypto');

const CONF = process.env.AGFO_RMT_GATE_CONFIG || '/opt/agfo-remote/gate/gate.json';
const cfg = JSON.parse(fs.readFileSync(CONF, 'utf8'));
const cookieKey = Buffer.from(cfg.cookie_key, 'hex').subarray(0, 32);
const tokenBuf = Buffer.from(cfg.token, 'utf8');
const allow = new Set(cfg.allow_ips || []);
const fails = new Map(); // ip -> {n, until}
const MAX_FAIL = 10, LOCK_MS = 15 * 60 * 1000;

function meshCookie(user) {
  // MeshCentral encodeCookie() ile ayni bicim: AES-256-GCM, iv(12)+tag(16)+veri, base64 (+ -> @, / -> $)
  const o = { u: user, a: 3, once: crypto.randomBytes(16).toString('hex'), time: Math.floor(Date.now() / 1000) };
  const iv = crypto.randomBytes(12);
  const c = crypto.createCipheriv('aes-256-gcm', cookieKey, iv);
  const data = Buffer.concat([c.update(JSON.stringify(o), 'utf8'), c.final()]);
  return Buffer.concat([iv, c.getAuthTag(), data]).toString('base64').replace(/\+/g, '@').replace(/\//g, '$');
}

function clientIp(req) {
  const ip = (req.socket.remoteAddress || '').replace(/^::ffff:/, '');
  // OpenLiteSpeed vekili (remote.agfo.net.tr) arkasinda gercek adres X-Forwarded-For'un son degeri
  if ((ip === '127.0.0.1' || ip === '::1') && req.headers['x-forwarded-for']) {
    const xs = String(req.headers['x-forwarded-for']).split(',');
    return xs[xs.length - 1].trim();
  }
  return ip;
}

function viaEmbed(req) {
  const h = String(req.headers['x-forwarded-host'] || req.headers.host || '').split(':')[0].toLowerCase();
  return !!cfg.embed_host && h === cfg.embed_host.toLowerCase();
}

function send(res, code, body, headers) {
  res.writeHead(code, Object.assign({
    'Content-Type': 'text/plain; charset=utf-8',
    'Cache-Control': 'no-store',
    'Referrer-Policy': 'no-referrer',
    'X-Content-Type-Options': 'nosniff',
  }, headers || {}));
  res.end(body || '');
}

function esc(v) {
  return String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}

// Ayni IP icin hatali token denemelerini sayar; dogruysa true
function checkToken(ip, value) {
  const f = fails.get(ip);
  if (f && f.until > Date.now()) return 'locked';
  const t = Buffer.from(value || '', 'utf8');
  if (t.length === tokenBuf.length && crypto.timingSafeEqual(t, tokenBuf)) { fails.delete(ip); return true; }
  const n = (f && f.until <= Date.now() && f.n >= MAX_FAIL) ? 1 : ((f ? f.n : 0) + 1);
  fails.set(ip, { n, until: n >= MAX_FAIL ? Date.now() + LOCK_MS : 0 });
  log('red ' + ip + ' (' + n + ')');
  return false;
}

function readBody(req, cb) {
  let size = 0; const parts = [];
  req.on('data', (d) => { size += d.length; if (size > 16384) { req.destroy(); return; } parts.push(d); });
  req.on('end', () => { try { cb(JSON.parse(Buffer.concat(parts).toString('utf8') || '{}')); } catch (e) { cb(null); } });
}

function readStatus() {
  try { return JSON.parse(fs.readFileSync(cfg.status, 'utf8')); } catch (e) { return null; }
}

const FRAME = "frame-ancestors 'self' https://agfo.net.tr https://*.agfo.net.tr";

function settingsPage() {
  const sec = cfg.security || {}, sm = cfg.smtp || {}, st = readStatus();
  const sel = (v) => (sec.mode || 'off') === v ? ' selected' : '';
  return `<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>AGFO Remote Ayarlar</title><style>
:root{color-scheme:light;--ink:#1f2547;--dim:#5b6285;--line:#e1e5f5;--violet:#5a45f0;--orange:#ff5f3d;--pink:#ff3d7f;--ok:#0f7b5c;--err:#c0262d}
*{box-sizing:border-box}a{text-decoration:none}
body{margin:0;min-height:100vh;font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--ink);
background:radial-gradient(1100px 520px at 105% -10%,rgba(255,61,127,.55),transparent 60%),radial-gradient(900px 480px at -10% 110%,rgba(31,99,240,.6),transparent 60%),linear-gradient(160deg,#17205c 0%,#2b1a6b 55%,#3d1773 100%) fixed}
header{display:flex;align-items:center;gap:10px;padding:18px 28px;color:#fff}
header b{font-size:18px;letter-spacing:.2px}header span{color:#c9cdf2}
main{max-width:640px;margin:0 auto 40px;padding:0 16px}
.card{background:#fff;border-radius:16px;box-shadow:0 18px 50px rgba(15,10,60,.45);padding:22px 24px;margin-bottom:16px}
h2{margin:0 0 14px;font-size:15px;text-transform:uppercase;letter-spacing:.6px;color:var(--violet)}
.row{display:grid;grid-template-columns:150px 1fr;gap:10px;align-items:center;margin-bottom:12px}
label{font-weight:600}
input,select{width:100%;padding:9px 11px;border:1px solid var(--line);border-radius:8px;font:inherit;color:var(--ink);background:#fbfbff}
input:focus,select:focus{outline:2px solid rgba(90,69,240,.35);border-color:var(--violet)}
input[type=checkbox]{width:auto}
.acts{display:flex;gap:10px;justify-content:flex-end}
button{border:0;border-radius:10px;padding:10px 18px;font:600 15px system-ui,sans-serif;cursor:pointer;color:#fff}
.save{background:linear-gradient(90deg,var(--orange),var(--pink))}.test{background:var(--violet)}
button:disabled{opacity:.6;cursor:wait}
#msg{min-height:22px;font-weight:600}.ok{color:var(--ok)}.err{color:var(--err)}
@media(max-width:560px){.row{grid-template-columns:1fr;gap:4px}}
</style></head><body>
<header><b>AGFO Remote</b><span>Ayarlar</span></header>
<main><form id="f" autocomplete="off">
<input type="hidden" name="t" value="${esc(cfg.token)}">
<div class="card"><h2>Doğrulama</h2>
<div class="row"><label for="mode">Yöntem</label><select id="mode" name="mode"><option value="off"${sel('off')}>Kapalı</option><option value="email"${sel('email')}>E-posta kodu</option><option value="app"${sel('app')}>Uygulama</option></select></div>
<div class="row"><label for="remember_days">Hatırla (gün)</label><input id="remember_days" name="remember_days" type="number" min="0" max="30" value="${esc(sec.remember_days == null ? 1 : sec.remember_days)}"></div>
<div class="row"><label for="email">Kod adresi</label><input id="email" name="email" type="email" value="${esc(cfg.admin_email)}"></div>
</div>
<div class="card"><h2>E-posta hesabı</h2>
<div class="row"><label for="host">Sunucu</label><input id="host" name="host" value="${esc(sm.host)}"></div>
<div class="row"><label for="port">Port</label><input id="port" name="port" type="number" value="${esc(sm.port)}"></div>
<div class="row"><label for="user">Kullanıcı</label><input id="user" name="user" value="${esc(sm.user)}"></div>
<div class="row"><label for="pass">Şifre</label><input id="pass" name="pass" type="password" placeholder="${sm.pass ? '••••••••' : ''}"></div>
<div class="row"><label for="from">Gönderen</label><input id="from" name="from" value="${esc(sm.from)}"></div>
<div class="row"><label for="tls">TLS</label><input id="tls" name="tls" type="checkbox"${['1', 'true', 'True', 'yes'].indexOf(String(sm.tls)) >= 0 ? ' checked' : ''}></div>
</div>
<div class="card"><div id="msg" class="${st ? (st.ok ? 'ok' : 'err') : ''}">${st ? esc(st.message + ' · ' + st.time) : ''}</div>
<div class="acts"><button type="button" class="test" id="bt">Test gönder</button><button type="submit" class="save" id="bs">Kaydet</button></div></div>
</form></main>
<script>
const f=document.getElementById('f'),msg=document.getElementById('msg');
function data(){const d=Object.fromEntries(new FormData(f));d.tls=document.getElementById('tls').checked?'1':'0';if(!d.pass)d.pass=null;return d}
function show(t,ok){msg.textContent=t;msg.className=ok?'ok':'err'}
async function post(u,b){const r=await fetch(u,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(b)});return r.json().catch(()=>({ok:false,message:'Hata '+r.status}))}
document.getElementById('bt').onclick=async(e)=>{e.target.disabled=true;show('Gönderiliyor…',true);const r=await post('/ayarlar/test',data());show(r.message,r.ok);e.target.disabled=false};
f.onsubmit=async(e)=>{e.preventDefault();const b=document.getElementById('bs');b.disabled=true;show('Kaydediliyor…',true);
const r=await post('/ayarlar',data());if(!r.ok){show(r.message,false);b.disabled=false;return}
show('Uygulanıyor…',true);const t0=Date.now();
const poll=async()=>{try{const s=await (await fetch('/ayarlar/durum?t='+encodeURIComponent(f.t.value))).json();if(s&&s.time&&s.stamp>r.stamp){show(s.message+' · '+s.time,s.ok);b.disabled=false;return}}catch(x){}
if(Date.now()-t0>90000){show('Yanıt yok; sayfayı yenileyin',false);b.disabled=false;return}setTimeout(poll,2000)};setTimeout(poll,3000)};
</script></body></html>`;
}

function sendTest(d, res) {
  const sm = cfg.smtp || {};
  let nodemailer;
  try { nodemailer = require(require('path').join(cfg.mc_dir, 'node_modules', 'nodemailer')); } catch (e) {
    return json(res, 200, { ok: false, message: 'Test için önce bir kez kaydedin' });
  }
  const to = String(d.email || '').trim();
  if (!/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(to)) return json(res, 200, { ok: false, message: 'Kod adresi geçersiz' });
  const host = String(d.host || '').trim();
  if (!host) return json(res, 200, { ok: false, message: 'Sunucu boş' });
  const opt = { host, port: parseInt(d.port, 10) || 25, secure: d.tls === '1', tls: { rejectUnauthorized: false },
    connectionTimeout: 15000, greetingTimeout: 15000, socketTimeout: 20000 };
  const user = String(d.user || '').trim(), pass = d.pass == null ? (sm.pass || '') : String(d.pass);
  if (user) opt.auth = { user, pass };
  nodemailer.createTransport(opt).sendMail({
    from: String(d.from || '').trim() || 'noreply@agfocert.net', to,
    subject: 'AGFO Remote test', text: 'AGFO Remote e-posta ayarı çalışıyor. ' + new Date().toISOString(),
  }, (err, info) => {
    if (err) { log('test hata ' + err.message); return json(res, 200, { ok: false, message: 'Gönderilemedi: ' + err.message }); }
    log('test ' + to + ' ' + (info && info.response));
    json(res, 200, { ok: true, message: 'Gönderildi: ' + to + ' (' + String(info && info.response || '').slice(0, 60) + ')' });
  });
}

function json(res, code, obj) {
  send(res, code, JSON.stringify(obj), { 'Content-Type': 'application/json; charset=utf-8' });
}

function log(msg) {
  process.stdout.write(new Date().toISOString() + ' ' + msg + '\n');
}

const server = https.createServer({
  cert: fs.readFileSync(cfg.cert),
  key: fs.readFileSync(cfg.key),
  minVersion: 'TLSv1.2',
}, (req, res) => {
  const url = new URL(req.url, 'https://gate.local');
  const ip = clientIp(req);
  if (url.pathname === '/healthz' && req.method === 'GET') return send(res, 200, 'ok');
  if (allow.size && !allow.has(ip)) return send(res, 404);

  // giris: sabit token -> tek kullanimlik MeshCentral jetonu
  if ((url.pathname === '/' || url.pathname === '/go') && req.method === 'GET') {
    const r = checkToken(ip, url.searchParams.get('t'));
    if (r === 'locked') return send(res, 429, 'Cok fazla hatali deneme');
    if (r !== true) return send(res, 404);
    const target = (viaEmbed(req) && cfg.mesh_url_embed ? cfg.mesh_url_embed : cfg.mesh_url) + '?key=' + encodeURIComponent(cfg.login_key) +
      '&login=' + encodeURIComponent(meshCookie(cfg.user));
    log('giris ' + ip + ' -> ' + cfg.user);
    return send(res, 302, '', { Location: target });
  }

  // ayarlar ekrani
  if (url.pathname === '/ayarlar' && req.method === 'GET') {
    const r = checkToken(ip, url.searchParams.get('t'));
    if (r === 'locked') return send(res, 429, 'Cok fazla hatali deneme');
    if (r !== true) return send(res, 404);
    return send(res, 200, settingsPage(), { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': FRAME });
  }
  if (url.pathname === '/ayarlar/durum' && req.method === 'GET') {
    if (checkToken(ip, url.searchParams.get('t')) !== true) return send(res, 404);
    const st = readStatus() || {};
    try { st.stamp = fs.statSync(cfg.status).mtimeMs; } catch (e) { st.stamp = 0; }
    return json(res, 200, st);
  }
  if ((url.pathname === '/ayarlar' || url.pathname === '/ayarlar/test') && req.method === 'POST') {
    const origin = req.headers.origin;
    const host = String(req.headers['x-forwarded-host'] || req.headers.host || '');
    if (origin && origin !== 'https://' + host && origin !== 'https://' + req.headers.host) return send(res, 403);
    return readBody(req, (d) => {
      if (!d || checkToken(ip, d.t) !== true) return send(res, 404);
      if (url.pathname === '/ayarlar/test') return sendTest(d, res);
      if (['off', 'email', 'app'].indexOf(d.mode) < 0) return json(res, 200, { ok: false, message: 'Yöntem geçersiz' });
      const em = String(d.email || '').trim();
      if (d.mode === 'email' && !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(em)) return json(res, 200, { ok: false, message: 'Kod adresi gerekli' });
      if (d.mode === 'email' && !String(d.host || '').trim()) return json(res, 200, { ok: false, message: 'E-posta kodu için sunucu gerekli' });
      const pending = {
        mode: d.mode, remember_days: parseInt(d.remember_days, 10) || 0, email: em,
        smtp: { host: String(d.host || '').trim(), port: String(parseInt(d.port, 10) || 25), user: String(d.user || '').trim(),
          from: String(d.from || '').trim(), tls: d.tls === '1' ? '1' : '0', pass: d.pass == null ? null : String(d.pass) },
      };
      let stamp = 0;
      try { stamp = fs.statSync(cfg.status).mtimeMs; } catch (e) { }
      const tmp = cfg.pending + '.tmp';
      fs.writeFileSync(tmp, JSON.stringify(pending), { mode: 0o600 });
      fs.renameSync(tmp, cfg.pending);
      log('ayar kaydedildi ' + ip + ' mode=' + d.mode);
      json(res, 200, { ok: true, stamp });
    });
  }
  send(res, 404);
});

// OpenLiteSpeed 'websocket' yonergesi arka uca yalnizca sifresiz baglanir: 127.0.0.1 uzerinde
// sifresiz dinleyip baglantiyi TLS ile MeshCentral'a aktaran yerel aktarici (yalniz sunucu ici).
if (cfg.relay_port && cfg.mesh_port) {
  net.createServer((c) => {
    c.setNoDelay(true);
    const m = tls.connect({ host: '127.0.0.1', port: cfg.mesh_port, servername: cfg.mesh_servername || undefined, rejectUnauthorized: false });
    m.setNoDelay(true);
    c.pipe(m); m.pipe(c);
    const end = () => { c.destroy(); m.destroy(); };
    c.on('error', end); m.on('error', end); c.on('close', end); m.on('close', end);
  }).listen(cfg.relay_port, '127.0.0.1', () => log('websocket aktarici 127.0.0.1:' + cfg.relay_port));
}

server.headersTimeout = 10000;
server.requestTimeout = 15000;
server.listen(cfg.port, cfg.bind || '0.0.0.0', () => log('AGFO Remote gecidi ' + cfg.port + ' portunda'));
