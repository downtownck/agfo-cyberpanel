// AGFO Remote giris gecidi.
// CyberPanel ve Domain Center menulerindeki sabit token'li linki dogrular,
// her tiklamada MeshCentral icin 60 dakikalik, TEK KULLANIMLIK bir giris jetonu
// uretir ve panele yonlendirir. Yalnizca Node.js cekirdek modulleri.
'use strict';
const fs = require('fs');
const https = require('https');
const http = require('http');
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
  // Domain Center ve AGFO Panel alt alan adlari: giris ayni adreste kalir
  return [cfg.embed_host, cfg.panel_host].some((x) => x && h === x.toLowerCase()) ? h : '';
}

// Panel adresi icin izin: <bitis>.<imza>
function passSign(exp) { return crypto.createHmac('sha256', cfg.cookie_key).update('agfo-panel-izin:' + exp).digest('hex'); }
function passOk(v) {
  const [exp, sig] = String(v).split('.');
  if (!/^\d{10}$/.test(exp || '') || !/^[0-9a-f]{64}$/.test(sig || '') || +exp < Date.now() / 1000) return false;
  return crypto.timingSafeEqual(Buffer.from(sig), Buffer.from(passSign(exp)));
}
function passHeader(req) {
  if (!cfg.panel_host || viaEmbed(req) !== cfg.panel_host.toLowerCase()) return {};
  const exp = Math.floor(Date.now() / 1000) + 43200;
  return { 'Set-Cookie': 'agfo_izin=' + exp + '.' + passSign(exp) + '; Path=/; Max-Age=43200; Secure; HttpOnly; SameSite=Lax' };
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

const FRAME = "frame-ancestors 'self' https://agfo.net.tr https://*.agfo.net.tr" + (/^https:\/\/[a-z0-9.-]+$/.test(cfg.panel_origin || '') ? ' ' + cfg.panel_origin : '');
function meshBase(req) { const h = viaEmbed(req); return h ? 'https://' + h + '/' : cfg.mesh_url; }
const path = require('path');

// ---------- kisiler (toplu ekleme, kisiye ozel link, 6 haneli kod) ----------
const PEOPLE = path.join(path.dirname(CONF), 'people.json');
const CODE_MIN = 60;
const codes = new Map(); // kod -> {pid, exp}

function loadPeople() { try { return JSON.parse(fs.readFileSync(PEOPLE, 'utf8')); } catch (e) { return []; } }
function savePeople(list) {
  const tmp = PEOPLE + '.tmp';
  fs.writeFileSync(tmp, JSON.stringify(list, null, 1), { mode: 0o600 });
  fs.renameSync(tmp, PEOPLE);
}
function rndToken(n) {
  const a = 'ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789'; let s = '';
  const b = crypto.randomBytes(n); for (let i = 0; i < n; i++) s += a[b[i] % a.length]; return s;
}
// Ekip anahtarlari: herkes ayni paketi kurar; paket bir anahtarla gelir (ortak ya da gruba ozel)
const KEYS = path.join(path.dirname(CONF), 'keys.json');
function loadKeys() { try { const d = JSON.parse(fs.readFileSync(KEYS, 'utf8')); return Array.isArray(d.keys) ? d.keys : []; } catch (e) { return []; } }
function saveKeys(list) {
  fs.writeFileSync(KEYS + '.tmp', JSON.stringify({ keys: list }, null, 1), { mode: 0o600 });
  fs.renameSync(KEYS + '.tmp', KEYS);
}
function ensureKeys() {
  if (loadKeys().length) return;
  saveKeys([{ id: rndToken(8), label: 'Ortak', key: rndToken(32), created: new Date().toISOString() }]);
  log('ortak anahtar olusturuldu');
}
function keyByValue(v) { return loadKeys().find((k) => typeof v === 'string' && k.key.length === v.length && crypto.timingSafeEqual(Buffer.from(k.key), Buffer.from(v))); }
function keyRows() {
  const ks = loadKeys(), pe = loadPeople();
  let h = '<table>';
  for (const k of ks) {
    h += '<tr><td class="l"><b>' + esc(k.label) + '</b></td><td><code>' + esc(k.key.slice(0, 6)) + '…</code></td><td style="text-align:right;white-space:nowrap">' +
      '<button type="button" class="copy" data-l="' + esc(personBase() + 'k/' + k.key + '/paket.zip') + '">Link</button> ' +
      '<a class="btn copy" href="/ayarlar/paket.zip?t=' + esc(cfg.token) + '&amp;k=' + esc(k.id) + '">İndir</a> ' +
      (ks.length > 1 ? '<button type="button" class="del" data-k="' + esc(k.id) + '">Sil</button>' : '') + '</td></tr>';
  }
  if (pe.length) h += '<tr><td class="l dim">Eski kişi linkleri</td><td class="dim">' + pe.length + '</td><td style="text-align:right"><button type="button" class="del" data-eski="1">Kaldır</button></td></tr>';
  return h + '</table>';
}
function hubReq(method, p2, cb) {
  const r = http.request({ host: '127.0.0.1', port: cfg.hub_port || 18132, path: p2, method, headers: { 'X-Agfo-Internal': cfg.token } }, (up) => {
    let b = ''; up.setEncoding('utf8'); up.on('data', (c) => { b += c; }); up.on('end', () => { try { cb(null, JSON.parse(b)); } catch (e) { cb(e); } });
  });
  r.on('error', (e) => cb(e)); r.setTimeout(5000, () => r.destroy(new Error('zaman asimi'))); r.end();
}

function personBase() {
  return cfg.embed_host ? 'https://' + cfg.embed_host + '/' : String(cfg.public_url || '').replace(/\/?$/, '/');
}
function personLink(p) { return personBase() + 'k/' + p.token; }
function codeFor(pid) {
  const now = Date.now();
  for (const [c, v] of codes) { if (v.exp < now) codes.delete(c); else if (v.pid === pid) return { code: c, exp: v.exp }; }
  let c;
  do { c = String(crypto.randomInt(100000, 1000000)); } while (codes.has(c));
  const exp = now + CODE_MIN * 60000;
  codes.set(c, { pid, exp });
  return { code: c, exp };
}

// MeshCentral'a yonetici olarak tek, kalici kontrol baglantisi
let mready = null; const mpending = new Map(); let mseq = 0;
function meshConn() {
  if (mready) return mready;
  mready = new Promise((resolve, reject) => {
    const WS = require(path.join(cfg.mc_dir, 'node_modules', 'ws'));
    const url = 'wss://127.0.0.1:' + cfg.mesh_port + '/control.ashx?key=' + encodeURIComponent(cfg.login_key) +
      '&auth=' + encodeURIComponent(meshCookie(cfg.user));
    const w = new WS(url, { rejectUnauthorized: false, servername: cfg.mesh_servername || undefined });
    let ok = false;
    const t = setTimeout(() => { if (!ok) { try { w.terminate(); } catch (e) { } reject(new Error('MeshCentral yanit vermedi')); } }, 10000);
    w.on('message', (m) => {
      let j; try { j = JSON.parse(m); } catch (e) { return; }
      if (j.action === 'close' && !ok) { clearTimeout(t); reject(new Error('MeshCentral girisi reddetti: ' + (j.cause || ''))); return; }
      if (!ok && (j.action === 'serverinfo' || j.action === 'userinfo')) { ok = true; clearTimeout(t); resolve(w); }
      if (j.responseid && mpending.has(j.responseid)) { const f = mpending.get(j.responseid); mpending.delete(j.responseid); f(j); }
    });
    w.on('close', () => { mready = null; if (!ok) { clearTimeout(t); reject(new Error('MeshCentral baglantisi kapandi')); } });
    w.on('error', (e) => { mready = null; if (!ok) { clearTimeout(t); reject(e); } });
  });
  mready.catch(() => { mready = null; });
  return mready;
}
async function meshCmd(cmd) {
  const w = await meshConn();
  const id = 'agfo' + (++mseq);
  cmd.responseid = id;
  return new Promise((resolve, reject) => {
    mpending.set(id, resolve);
    w.send(JSON.stringify(cmd));
    setTimeout(() => { if (mpending.has(id)) { mpending.delete(id); reject(new Error('MeshCentral yanit vermedi')); } }, 15000);
  });
}
// kisi gruplari: bildirim + gizlilik cubugu (1|2|4|64)
const PERSON_CONSENT = 71;

function page(title, body, extraHead) {
  return `<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)}</title><style>
:root{color-scheme:light;--ink:#1f2547;--dim:#5b6285;--line:#e1e5f5;--violet:#5a45f0;--orange:#ff5f3d;--pink:#ff3d7f;--ok:#0f7b5c;--err:#c0262d}
*{box-sizing:border-box}a{text-decoration:none}
body{margin:0;min-height:100vh;font:15px/1.45 system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;color:var(--ink);
background:radial-gradient(1100px 520px at 105% -10%,rgba(255,61,127,.55),transparent 60%),radial-gradient(900px 480px at -10% 110%,rgba(31,99,240,.6),transparent 60%),linear-gradient(160deg,#17205c 0%,#2b1a6b 55%,#3d1773 100%) fixed}
header{display:flex;align-items:center;gap:10px;padding:18px 28px;color:#fff}header b{font-size:18px}header span{color:#c9cdf2}header .sp{flex:1}
header a{color:#fff;background:rgba(255,255,255,.14);padding:7px 14px;border-radius:9px;font-weight:600}
main{max-width:720px;margin:0 auto 40px;padding:0 16px}
.card{background:#fff;border-radius:16px;box-shadow:0 18px 50px rgba(15,10,60,.45);padding:22px 24px;margin-bottom:16px}
h2{margin:0 0 14px;font-size:15px;text-transform:uppercase;letter-spacing:.6px;color:var(--violet)}
.row{display:grid;grid-template-columns:150px 1fr;gap:10px;align-items:center;margin-bottom:12px}
label{font-weight:600}
input,select,textarea{width:100%;padding:9px 11px;border:1px solid var(--line);border-radius:8px;font:inherit;color:var(--ink);background:#fbfbff}
textarea{min-height:110px;resize:vertical}
input:focus,select:focus,textarea:focus{outline:2px solid rgba(90,69,240,.35);border-color:var(--violet)}
input[type=checkbox]{width:auto}
.acts{display:flex;gap:10px;justify-content:flex-end;margin-top:10px}
button,.btn{border:0;border-radius:10px;padding:10px 18px;font:600 15px system-ui,sans-serif;cursor:pointer;color:#fff;display:inline-block}
.save,.btn{background:linear-gradient(90deg,var(--orange),var(--pink))}.test{background:var(--violet)}.del{background:#e9ebf7;color:var(--ink);padding:6px 12px;font-size:13px}
.copy{background:var(--violet);padding:6px 12px;font-size:13px}
button:disabled{opacity:.6;cursor:wait}
#msg,.msg{min-height:22px;font-weight:600}.ok{color:var(--ok)}.err{color:var(--err)}
table{width:100%;border-collapse:collapse}td{padding:8px 6px;border-top:1px solid var(--line);vertical-align:middle}td.l{width:45%}
td input{font-size:12px;padding:6px 8px}
.code{font:700 44px/1.1 ui-monospace,Consolas,monospace;letter-spacing:6px;text-align:center;color:var(--violet);padding:14px 0}
.big{font-size:28px;letter-spacing:8px;text-align:center}
.center{text-align:center}.dim{color:var(--dim)}
@media(max-width:560px){.row{grid-template-columns:1fr;gap:4px}}
</style>${extraHead || ''}</head><body>${body}</body></html>`;
}

function personPage(p) {
  const c = codeFor(p.id);
  const mins = Math.max(1, Math.round((c.exp - Date.now()) / 60000));
  return page('AGFO Remote', `<header><b>AGFO Remote</b><span>${esc(p.name)}</span></header><main>
<div class="card"><h2>AGFO Remote uygulaması</h2>
<p class="center"><a class="btn" href="/k/${esc(p.token)}/paket.zip">Paketi indir</a></p>
<ol class="dim"><li>ZIP'i bir klasöre çıkarın (sağ tık → Tümünü ayıkla).</li><li><b>kur.bat</b> dosyasına çift tıklayın.</li><li>Program açılır; listede ekibi görürsünüz.</li></ol></div>
<div class="card"><h2>Tek seferlik bağlantı</h2>
<p class="center"><a class="btn" style="background:var(--violet)" href="/k/${esc(p.token)}/indir">Programı indir</a></p>
<p class="dim center">İnen dosyayı açın, <b>Connect</b>'e basın ve bu kodu iletin:</p>
<div class="code">${c.code.slice(0, 3)} ${c.code.slice(3)}</div>
<p class="dim center">${mins} dakika geçerli</p></div></main>`);
}

function connectPage() {
  return page('AGFO Remote Bağlan', `<header><b>AGFO Remote</b><span>Bağlan</span><span class="sp"></span><a href="/ayarlar?t=${esc(cfg.token)}">Ayarlar</a></header><main>
<div class="card"><h2>Kod</h2><form id="f" autocomplete="off">
<input id="code" class="big" inputmode="numeric" maxlength="7" placeholder="000 000" autofocus>
<div class="acts"><button class="save" id="b">Bağlan</button></div><div id="msg"></div></form></div></main>
<script>
const f=document.getElementById('f'),m=document.getElementById('msg'),b=document.getElementById('b');
f.onsubmit=async(e)=>{e.preventDefault();const code=document.getElementById('code').value.replace(/\D/g,'');if(code.length!==6){m.textContent='6 haneli kod girin';m.className='err';return}
b.disabled=true;m.textContent='Aranıyor…';m.className='ok';
const r=await (await fetch('/baglan',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({t:${JSON.stringify(cfg.token)},code})})).json().catch(()=>({ok:false,message:'Hata'}));
if(r.ok){m.textContent=r.message;location.href=r.url}else{m.textContent=r.message;m.className='err';b.disabled=false}};
</script>`);
}

function peopleRows() {
  const list = loadPeople();
  if (!list.length) return '<p class="dim">Kayıt yok</p>';
  return '<table>' + list.map((p) => `<tr><td><b>${esc(p.name)}</b>${p.email ? '<br><span class="dim">' + esc(p.email) + '</span>' : ''}</td>
<td class="l"><input readonly value="${esc(personLink(p))}"></td>
<td><button type="button" class="copy" data-l="${esc(personLink(p))}">Kopyala</button></td>
<td><button type="button" class="del" data-id="${esc(p.id)}">Sil</button></td></tr>`).join('') + '</table>';
}

async function addPeople(lines) {
  const list = loadPeople(); const added = []; const errors = [];
  for (const raw of String(lines || '').split(/\r?\n/).slice(0, 200)) {
    const line = raw.trim(); if (!line) continue;
    const parts = line.split(/[;,\t]/).map((x) => x.trim()).filter(Boolean);
    let name = parts[0] || '', email = parts.find((x) => /@/.test(x)) || '';
    if (/@/.test(name)) { email = name; name = name.split('@')[0]; }
    name = name.slice(0, 80);
    if (!name) continue;
    if (list.some((p) => p.name.toLowerCase() === name.toLowerCase() && (p.email || '') === email)) { errors.push(name + ': zaten var'); continue; }
    const r = await meshCmd({ action: 'createmesh', meshname: 'Kişi: ' + name, meshtype: 2, desc: email || 'AGFO Remote kişi', consent: PERSON_CONSENT });
    if (r.result !== 'ok' || !r.meshid) { errors.push(name + ': ' + (r.result || 'grup açılamadı')); continue; }
    const p = { id: rndToken(10), name, email, token: rndToken(32), meshid: r.meshid, created: new Date().toISOString() };
    list.push(p); added.push(p);
  }
  savePeople(list);
  return { added: added.length, errors };
}

async function deletePerson(id) {
  const list = loadPeople(); const p = list.find((x) => x.id === id);
  if (!p) return false;
  try { await meshCmd({ action: 'deletemesh', meshid: p.meshid }); } catch (e) { log('grup silinemedi ' + e.message); }
  for (const [c, v] of codes) if (v.pid === id) codes.delete(c);
  savePeople(list.filter((x) => x.id !== id));
  return true;
}

async function findDevice(p) {
  const r = await meshCmd({ action: 'nodes', meshid: p.meshid });
  const nodes = (r.nodes && r.nodes[p.meshid]) || [];
  const online = nodes.filter((n) => (n.conn & 1) !== 0).sort((a, b) => (b.agct || 0) - (a.agct || 0));
  return online[0] || null;
}

// ---------- kisiye ozel istemci paketi (kaynak + kur.bat + kisisel anahtar) ----------
const zlib = require('zlib');
const CRC_T = (() => { const t = new Int32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = (c & 1) ? (0xEDB88320 ^ (c >>> 1)) : (c >>> 1); t[n] = c; } return t; })();
function crc32(b) { let c = -1; for (let i = 0; i < b.length; i++) c = CRC_T[(c ^ b[i]) & 0xff] ^ (c >>> 8); return (c ^ -1) >>> 0; }
function makeZip(files) { // files: [{name, data(Buffer)}]
  const parts = [], central = []; let off = 0;
  const now = new Date();
  const dt = ((now.getHours() << 11) | (now.getMinutes() << 5) | (now.getSeconds() >> 1)) & 0xffff;
  const dd = (((now.getFullYear() - 1980) << 9) | ((now.getMonth() + 1) << 5) | now.getDate()) & 0xffff;
  for (const f of files) {
    const name = Buffer.from(f.name, 'utf8'), crc = crc32(f.data), comp = zlib.deflateRawSync(f.data, { level: 9 });
    const lh = Buffer.alloc(30); lh.writeUInt32LE(0x04034b50, 0); lh.writeUInt16LE(20, 4); lh.writeUInt16LE(0x0800, 6); lh.writeUInt16LE(8, 8);
    lh.writeUInt16LE(dt, 10); lh.writeUInt16LE(dd, 12); lh.writeUInt32LE(crc, 14); lh.writeUInt32LE(comp.length, 18); lh.writeUInt32LE(f.data.length, 22);
    lh.writeUInt16LE(name.length, 26); lh.writeUInt16LE(0, 28);
    parts.push(lh, name, comp);
    const ch = Buffer.alloc(46); ch.writeUInt32LE(0x02014b50, 0); ch.writeUInt16LE(20, 4); ch.writeUInt16LE(20, 6); ch.writeUInt16LE(0x0800, 8); ch.writeUInt16LE(8, 10);
    ch.writeUInt16LE(dt, 12); ch.writeUInt16LE(dd, 14); ch.writeUInt32LE(crc, 16); ch.writeUInt32LE(comp.length, 20); ch.writeUInt32LE(f.data.length, 24);
    ch.writeUInt16LE(name.length, 28); ch.writeUInt32LE(off, 42);
    central.push(ch, name);
    off += lh.length + name.length + comp.length;
  }
  const cd = Buffer.concat(central);
  const end = Buffer.alloc(22); end.writeUInt32LE(0x06054b50, 0); end.writeUInt16LE(files.length, 8); end.writeUInt16LE(files.length, 10);
  end.writeUInt32LE(cd.length, 12); end.writeUInt32LE(off, 16);
  return Buffer.concat(parts.concat([cd, end]));
}
function hubUrl() { return cfg.embed_host ? 'wss://' + cfg.embed_host + '/hub' : ''; }
function clientPackage(p, key) {
  const base = cfg.client_dir || path.join(path.dirname(path.dirname(CONF)), 'client');
  const files = [];
  const walk = (dir, rel) => {
    for (const n of fs.readdirSync(dir).sort()) {
      const full = path.join(dir, n), r = rel ? rel + '/' + n : n, st = fs.statSync(full);
      if (st.isDirectory()) walk(full, r); else if (n !== 'agfo-remote.json') files.push({ name: 'AGFO-Remote/' + r, data: fs.readFileSync(full) });
    }
  };
  walk(base, '');
  const conf = key ? { server: hubUrl(), key: key.key } : { server: hubUrl(), token: p.token, name: p.name };
  files.push({ name: 'AGFO-Remote/agfo-remote.json', data: Buffer.from(JSON.stringify(conf, null, 2) + '\r\n') });
  return makeZip(files);
}

function streamAgent(p, res) {
  const short = String(p.meshid).split('/')[2] || '';
  const q = '/meshagents?id=4&meshid=' + encodeURIComponent(short) + '&installflags=2';
  const r = https.get({ host: '127.0.0.1', port: cfg.mesh_port, path: q, servername: cfg.mesh_servername || undefined, rejectUnauthorized: false }, (up) => {
    if (up.statusCode !== 200) { up.resume(); return send(res, 502, 'Program alinamadi (' + up.statusCode + ')'); }
    const h = { 'Content-Type': 'application/octet-stream', 'Content-Disposition': 'attachment; filename="AGFO-Remote.exe"', 'Cache-Control': 'no-store' };
    if (up.headers['content-length']) h['Content-Length'] = up.headers['content-length'];
    res.writeHead(200, h); up.pipe(res);
  });
  r.on('error', (e) => send(res, 502, 'Program alinamadi'));
}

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
<header><b>AGFO Remote</b><span class="sp" style="flex:1"></span><a href="/go?t=${esc(cfg.token)}&amp;mesh=1" style="color:#fff;background:rgba(255,255,255,.14);padding:7px 14px;border-radius:9px;font-weight:600">MeshCentral</a></header>
<main><form id="f" autocomplete="off">
<input type="hidden" name="t" value="${esc(cfg.token)}">
<div class="card"><h2>Uygulama</h2>
<div id="kl">${keyRows()}</div>
<div class="acts"><input id="kad" placeholder="Yeni anahtar adı" style="max-width:240px"><button type="button" class="test" id="bk">Ekle</button></div>
<div id="km" class="msg"></div>
</div>
<div class="card"><h2>Bilgisayarlar</h2>
<div id="ml" class="dim">Yükleniyor…</div>
</div>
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
const km=document.getElementById('km'),kl=document.getElementById('kl'),ml=document.getElementById('ml');
function kmsg(r){km.textContent=r.message||'';km.className='msg '+(r.ok?'ok':'err');if(r.html!=null)kl.innerHTML=r.html}
document.getElementById('bk').onclick=async(e)=>{const n=document.getElementById('kad');if(!n.value.trim())return;e.target.disabled=true;
kmsg(await post('/ayarlar/anahtar',{t:f.t.value,label:n.value}));n.value='';e.target.disabled=false};
kl.onclick=async(e)=>{const c=e.target.closest('button.copy');
if(c){try{await navigator.clipboard.writeText(c.dataset.l);c.textContent='Kopyalandı';setTimeout(()=>c.textContent='Link',2000)}catch(x){prompt('İndirme linki',c.dataset.l)}return}
const d=e.target.closest('.del');if(!d)return;
if(d.dataset.k&&confirm('Bu anahtarla kurulan bilgisayarlar bağlanamaz. Silinsin mi?'))kmsg(await post('/ayarlar/anahtar-sil',{t:f.t.value,id:d.dataset.k}));
if(d.dataset.eski&&confirm('Eski kişi linkleriyle bağlanan bilgisayarlar bağlanamaz. Kaldırılsın mı?'))kmsg(await post('/ayarlar/eski-sil',{t:f.t.value}))};
function h(v){return String(v==null?'':v).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))}
function ago(t){if(!t)return'';const m=Math.round((Date.now()-t)/60000);return m<60?m+' dk önce':m<1440?Math.round(m/60)+' sa önce':Math.round(m/1440)+' gün önce'}
async function machines(){try{const r=await (await fetch('/ayarlar/bilgisayarlar?t='+encodeURIComponent(f.t.value))).json();
if(!r.ok){ml.textContent=r.message||'Alınamadı';return}
const rows=r.rows.sort((a,b)=>(b.online-a.online)||String(a.name).localeCompare(String(b.name),'tr'));
if(!rows.length){ml.textContent='Henüz bilgisayar yok';return}
ml.className='';ml.innerHTML='<table>'+rows.map(m=>'<tr><td class="l"><b>'+h(m.name)+'</b><br><span class="dim">'+h(m.host)+(m.user?' · '+h(m.user):'')+'</span></td><td>'+
(m.online?(m.busy?'<span class="ok">Oturumda</span>':'<span class="ok">Çevrimiçi</span>'):'<span class="dim">'+ago(m.last)+'</span>')+'<br><span class="dim">'+h(m.ver)+(m.key?' · '+h(m.key):'')+'</span></td>'+
'<td style="text-align:right"><button type="button" class="del" data-m="'+h(m.id)+'">Sil</button></td></tr>').join('')+'</table>'}catch(x){ml.textContent='Alınamadı'}}
ml.onclick=async(e)=>{const d=e.target.closest('.del');if(d&&confirm('Listeden silinsin mi?')){await post('/ayarlar/bilgisayar-sil',{t:f.t.value,id:d.dataset.m});machines()}};
machines();setInterval(machines,10000);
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
    if (url.searchParams.get('mesh') !== '1') return send(res, 200, settingsPage(), Object.assign({ 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': FRAME }, passHeader(req)));
    const target = meshBase(req) + '?key=' + encodeURIComponent(cfg.login_key) +
      '&login=' + encodeURIComponent(meshCookie(cfg.user));
    log('giris ' + ip + ' -> ' + cfg.user);
    return send(res, 302, '', Object.assign({ Location: target }, passHeader(req)));
  }

  // ayarlar ekrani
  if (url.pathname === '/ayarlar' && req.method === 'GET') {
    const r = checkToken(ip, url.searchParams.get('t'));
    if (r === 'locked') return send(res, 429, 'Cok fazla hatali deneme');
    if (r !== true) return send(res, 404);
    return send(res, 200, settingsPage(), { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': FRAME });
  }
  if (url.pathname === '/ayarlar/bilgisayarlar' && req.method === 'GET') {
    if (checkToken(ip, url.searchParams.get('t')) !== true) return send(res, 404);
    return hubReq('GET', '/hub/internal/list', (e, rows) => e ? json(res, 200, { ok: false, message: 'Hub yanıt vermedi' }) : json(res, 200, { ok: true, rows }));
  }
  if (url.pathname === '/ayarlar/paket.zip' && req.method === 'GET') {
    if (checkToken(ip, url.searchParams.get('t')) !== true) return send(res, 404);
    const k = loadKeys().find((x) => x.id === url.searchParams.get('k'));
    if (!k) return send(res, 404);
    try {
      const z = clientPackage(null, k);
      log('paket ' + ip + ' anahtar=' + k.label);
      res.writeHead(200, { 'Content-Type': 'application/zip', 'Content-Length': z.length, 'Cache-Control': 'no-store',
        'Content-Disposition': 'attachment; filename="AGFO-Remote.zip"' });
      return res.end(z);
    } catch (e) { log('paket hata ' + e.message); return send(res, 500, 'Paket hazirlanamadi'); }
  }
  if (url.pathname === '/ayarlar/durum' && req.method === 'GET') {
    if (checkToken(ip, url.searchParams.get('t')) !== true) return send(res, 404);
    const st = readStatus() || {};
    try { st.stamp = fs.statSync(cfg.status).mtimeMs; } catch (e) { st.stamp = 0; }
    return json(res, 200, st);
  }
  // kisi sayfasi (herkese acik, kisiye ozel token): program + 6 haneli kod
  const km = url.pathname.match(/^\/k\/([A-Za-z0-9]{20,64})(\/indir|\/paket\.zip|\/guncelle\.json)?$/);
  if (km && req.method === 'GET') {
    const kk = (km[2] === '/guncelle.json' || km[2] === '/paket.zip') ? keyByValue(km[1]) : null;
    // sabit indirme linki: /k/<ekip anahtari>/paket.zip -> her zaman sunucudaki en guncel program
    if (kk && km[2] === '/paket.zip') {
      try {
        const z = clientPackage(null, kk);
        log('paket (sabit link) ' + ip + ' anahtar=' + kk.label);
        res.writeHead(200, { 'Content-Type': 'application/zip', 'Content-Length': z.length, 'Cache-Control': 'no-store',
          'Content-Disposition': 'attachment; filename="AGFO-Remote.zip"' });
        return res.end(z);
      } catch (e) { log('paket hata ' + e.message); return send(res, 500, 'Paket hazirlanamadi'); }
    }
    const p = loadPeople().find((x) => x.token === km[1]) || (kk ? { name: 'anahtar ' + kk.label } : null);
    if (!p) return send(res, 404);
    if (km[2] === '/indir') { log('indir ' + ip + ' ' + p.name); return streamAgent(p, res); }
    if (km[2] === '/guncelle.json') {
      try {
        const cdir = cfg.client_dir || path.join(path.dirname(path.dirname(CONF)), 'client');
        // r=2 gondermeyen eski programlar (1.8.1 ve oncesi) yeni arayuzu derleyemez: once ara surume gecerler
        const bridge = path.join(path.dirname(cdir), 'client-gecis', 'src');
        const base = (url.searchParams.get('r') !== '2' && fs.existsSync(bridge)) ? bridge : path.join(cdir, 'src');
        const files = {};
        for (const f of fs.readdirSync(base)) if (/^[A-Za-z0-9_]+\.cs$/.test(f)) files[f] = fs.readFileSync(path.join(base, f), 'utf8');
        const m = (files['Program.cs'] || '').match(/Version\s*=\s*"([0-9.]+)"/);
        log('guncelle ' + ip + ' ' + p.name);
        return json(res, 200, { ok: true, version: m ? m[1] : '', files });
      } catch (e) { log('guncelle hata ' + e.message); return json(res, 500, { ok: false }); }
    }
    if (km[2] === '/paket.zip') {
      try {
        const z = clientPackage(p);
        log('paket ' + ip + ' ' + p.name);
        res.writeHead(200, { 'Content-Type': 'application/zip', 'Content-Length': z.length, 'Cache-Control': 'no-store',
          'Content-Disposition': 'attachment; filename="AGFO-Remote.zip"' });
        return res.end(z);
      } catch (e) { log('paket hata ' + e.message); return send(res, 500, 'Paket hazirlanamadi'); }
    }
    return send(res, 200, personPage(p), { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': FRAME });
  }

  // baglan ekrani (yonetici)
  if (url.pathname === '/baglan' && req.method === 'GET') {
    const r = checkToken(ip, url.searchParams.get('t'));
    if (r === 'locked') return send(res, 429, 'Cok fazla hatali deneme');
    if (r !== true) return send(res, 404);
    return send(res, 200, connectPage(), { 'Content-Type': 'text/html; charset=utf-8', 'Content-Security-Policy': FRAME });
  }
  if (url.pathname === '/baglan' && req.method === 'POST') {
    return readBody(req, async (d) => {
      if (!d || checkToken(ip, d.t) !== true) return send(res, 404);
      const v = codes.get(String(d.code || '').replace(/\D/g, ''));
      if (!v || v.exp < Date.now()) return json(res, 200, { ok: false, message: 'Kod geçersiz ya da süresi dolmuş' });
      const p = loadPeople().find((x) => x.id === v.pid);
      if (!p) return json(res, 200, { ok: false, message: 'Kişi bulunamadı' });
      try {
        const n = await findDevice(p);
        if (!n) return json(res, 200, { ok: false, message: p.name + ' henüz bağlanmadı' });
        const base = meshBase(req);
        const short = String(n._id).split('/')[2];
        const u = base + '?key=' + encodeURIComponent(cfg.login_key) + '&login=' + encodeURIComponent(meshCookie(cfg.user)) +
          '&gotonode=' + encodeURIComponent(short) + '&viewmode=11';
        log('baglan ' + ip + ' -> ' + p.name + ' (' + n.name + ')');
        return json(res, 200, { ok: true, message: p.name + ' · ' + n.name, url: u });
      } catch (e) { return json(res, 200, { ok: false, message: e.message }); }
    });
  }

  if (['/ayarlar/anahtar', '/ayarlar/anahtar-sil', '/ayarlar/eski-sil', '/ayarlar/bilgisayar-sil'].indexOf(url.pathname) >= 0 && req.method === 'POST') {
    const origin = req.headers.origin;
    const host = String(req.headers['x-forwarded-host'] || req.headers.host || '');
    if (origin && origin !== 'https://' + host && origin !== 'https://' + req.headers.host) return send(res, 403);
    return readBody(req, (d) => {
      if (!d || checkToken(ip, d.t) !== true) return send(res, 404);
      try {
        if (url.pathname === '/ayarlar/anahtar') {
          const label = String(d.label || '').replace(/[\u0000-\u001f<>]/g, '').trim().slice(0, 40);
          if (!label) return json(res, 200, { ok: false, message: 'Ad gerekli' });
          const ks = loadKeys(); ks.push({ id: rndToken(8), label, key: rndToken(32), created: new Date().toISOString() }); saveKeys(ks);
          log('anahtar eklendi ' + label);
          return json(res, 200, { ok: true, message: 'Eklendi', html: keyRows() });
        }
        if (url.pathname === '/ayarlar/anahtar-sil') {
          const ks = loadKeys(); if (ks.length < 2) return json(res, 200, { ok: false, message: 'Son anahtar silinemez', html: keyRows() });
          const rest = ks.filter((k) => k.id !== String(d.id || '')); saveKeys(rest);
          log('anahtar silindi ' + d.id);
          return json(res, 200, { ok: rest.length < ks.length, message: rest.length < ks.length ? 'Silindi' : 'Bulunamadı', html: keyRows() });
        }
        if (url.pathname === '/ayarlar/eski-sil') {
          savePeople([]); log('eski kisi linkleri kaldirildi');
          return json(res, 200, { ok: true, message: 'Kaldırıldı', html: keyRows() });
        }
        return hubReq('POST', '/hub/internal/forget/' + encodeURIComponent(String(d.id || '')), (e) => json(res, 200, { ok: !e, message: e ? 'Silinemedi' : 'Silindi' }));
      } catch (e) { return json(res, 200, { ok: false, message: e.message }); }
    });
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
// Panel adresinin websocket istekleri web sunucusunun Tailscale kuralindan gecmez. Kuraldan gecen giris
// sayfasi 12 saatlik imzali izin cerezi verir; bu adreste canli baglanti yalniz bu cerezle acilir.
function relayAllowed(head) {
  const get = (n) => head.split('\r\n').slice(1).filter((l) => l.toLowerCase().startsWith(n + ':')).map((l) => l.slice(n.length + 1).trim());
  const hosts = get('host').map((h) => h.split(':')[0].toLowerCase().replace(/\.$/, ''));
  if (hosts.length !== 1) return false;
  if (!cfg.panel_host || hosts[0] !== cfg.panel_host.toLowerCase()) return true;
  return get('cookie').join(';').split(';').some((c) => c.trim().startsWith('agfo_izin=') && passOk(c.trim().slice(10)));
}
function relay(c, first) {
  const m = tls.connect({ host: '127.0.0.1', port: cfg.mesh_port, servername: cfg.mesh_servername || undefined, rejectUnauthorized: false });
  m.setNoDelay(true);
  m.write(first);
  c.pipe(m); m.pipe(c);
  const end = () => { c.destroy(); m.destroy(); };
  c.on('error', end); m.on('error', end); c.on('close', end); m.on('close', end);
}
if (cfg.relay_port && cfg.mesh_port) {
  net.createServer((c) => {
    c.setNoDelay(true);
    let buf = Buffer.alloc(0);
    const drop = () => c.destroy();
    const t = setTimeout(drop, 10000);
    c.on('error', drop);
    c.on('close', () => clearTimeout(t));
    const onData = (d) => {
      buf = Buffer.concat([buf, d]);
      const i = buf.indexOf('\r\n\r\n');
      if (i < 0) { if (buf.length > 65536) drop(); return; }
      clearTimeout(t); c.removeListener('data', onData); c.pause();
      if (!relayAllowed(buf.subarray(0, i).toString('latin1'))) return c.end('HTTP/1.1 404 Not Found\r\nContent-Length: 0\r\nConnection: close\r\n\r\n');
      relay(c, buf);
    };
    c.on('data', onData);
  }).listen(cfg.relay_port, '127.0.0.1', () => log('websocket aktarici 127.0.0.1:' + cfg.relay_port));
}

server.headersTimeout = 10000;
server.requestTimeout = 15000;
try { ensureKeys(); } catch (e) { log('anahtar dosyasi yazilamadi ' + e.message); }
server.listen(cfg.port, cfg.bind || '0.0.0.0', () => log('AGFO Remote gecidi ' + cfg.port + ' portunda'));
