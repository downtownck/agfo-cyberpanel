// AGFO Remote Hub — kendi istemcimiz (AGFORemote.exe) icin bulusma ve aktarma sunucusu.
// Kisi listesi + cevrimici durum, baglanti istegi -> izin, ekran (ikili) ve girdi (JSON) aktarimi.
// Kimlik: ekip anahtari (keys.json; ortak ya da gruba ozel). Eski kisi anahtarlari (people.json) gecis icin kabul edilir.
// Her bilgisayar kendi kalici kimligiyle (mid) ve kullanicinin verdigi adla gorunur; gorulen bilgisayarlar machines.json'da.
// Yalnizca 127.0.0.1'de dinler; disariya OpenLiteSpeed 'websocket /hub' yonergesiyle acilir.
'use strict';
const fs = require('fs');
const path = require('path');
const http = require('http');
const crypto = require('crypto');

const CONF = process.env.AGFO_RMT_GATE_CONFIG || '/opt/agfo-remote/gate/gate.json';
const cfg = JSON.parse(fs.readFileSync(CONF, 'utf8'));
const WS = require(path.join(cfg.mc_dir, 'node_modules', 'ws'));
const PEOPLE = path.join(path.dirname(CONF), 'people.json');
const KEYS = path.join(path.dirname(CONF), 'keys.json');
const MACHINES = path.join(path.dirname(CONF), 'machines.json');
const KEEP_DAYS = 60;
const PORT = cfg.hub_port || 18132;
const MAX_FRAME = 8 * 1024 * 1024;

// Sunucudaki istemci kaynaginin surumu (otomatik guncelleme icin), dosya degisince yeniden okunur
let cvCache = { mt: 0, v: '' };
function clientVersion() {
  try {
    const f = path.join(cfg.client_dir || '/opt/agfo-remote/client', 'src', 'Program.cs');
    const mt = fs.statSync(f).mtimeMs;
    if (mt !== cvCache.mt) { const m = fs.readFileSync(f, 'utf8').match(/Version\s*=\s*"([0-9.]+)"/); cvCache = { mt, v: m ? m[1] : '' }; }
  } catch (e) { cvCache = { mt: 0, v: '' }; }
  return cvCache.v;
}

// ---------------- Matrix (Continuwuity) hesaplari ----------------
// Her bilgisayar (mid) icin @m<mid>:<sunucu> hesabi; sifre = HMAC(gizli, mid). Hub hesabi acar/oturum acar,
// erisim anahtarini istemciye verir; istemci mesajlari dogrudan Matrix'e (https://<sunucu>/_matrix) gonderir.
const MX = (cfg.mx_port && cfg.mx_server && cfg.mx_reg_token && cfg.mx_secret) ? cfg : null;
const MXTOK = path.join(path.dirname(CONF), 'matrix-tokens.json');
let mxTokens = {};
try { mxTokens = JSON.parse(fs.readFileSync(MXTOK, 'utf8')) || {}; } catch (e) { mxTokens = {}; }
function mxSave() { try { fs.writeFileSync(MXTOK + '.tmp', JSON.stringify(mxTokens), { mode: 0o600 }); fs.renameSync(MXTOK + '.tmp', MXTOK); } catch (e) { } }
function mxReq(method, p, body, token) {
  return new Promise((resolve) => {
    const data = body ? Buffer.from(JSON.stringify(body)) : null;
    const h = { 'Content-Type': 'application/json' };
    if (token) h.Authorization = 'Bearer ' + token;
    if (data) h['Content-Length'] = data.length;
    const r = http.request({ host: '127.0.0.1', port: MX.mx_port, path: p, method, headers: h }, (res) => {
      let b = ''; res.setEncoding('utf8'); res.on('data', (c) => { b += c; });
      res.on('end', () => { let j = {}; try { j = JSON.parse(b); } catch (e) { } resolve({ status: res.statusCode, json: j }); });
    });
    r.on('error', () => resolve({ status: 0, json: {} }));
    r.setTimeout(15000, () => r.destroy());
    if (data) r.write(data);
    r.end();
  });
}
function mxLocal(cid) { return /^[A-Za-z0-9]{8,64}$/.test(cid) ? 'm' + cid.toLowerCase() : null; }
const mxBusy = new Map();
function mxEnsure(cid, name) {
  if (!MX) return Promise.resolve(null);
  if (mxBusy.has(cid)) return mxBusy.get(cid);
  const pr = mxEnsure2(cid, name).catch((e) => { log('matrix hata ' + e.message); return null; }).finally(() => mxBusy.delete(cid));
  mxBusy.set(cid, pr);
  return pr;
}
async function mxEnsure2(cid, name) {
  const local = mxLocal(cid); if (!local) return null;
  const user = '@' + local + ':' + MX.mx_server;
  const c = mxTokens[cid];
  if (c && c.token) {
    const w = await mxReq('GET', '/_matrix/client/v3/account/whoami', null, c.token);
    if (w.status === 200) return c;
  }
  const pass = crypto.createHmac('sha256', MX.mx_secret).update(cid).digest('hex');
  const dev = { device_id: 'AGFOREMOTE', initial_device_display_name: 'AGFO Remote' };
  let r = await mxReq('POST', '/_matrix/client/v3/login', Object.assign({ type: 'm.login.password', identifier: { type: 'm.id.user', user: local }, password: pass }, dev));
  if (r.status !== 200) {
    // kayit (kayit anahtari ile; gerekirse m.login.dummy asamasi)
    const reg = Object.assign({ username: local, password: pass, inhibit_login: false }, dev);
    r = await mxReq('POST', '/_matrix/client/v3/register', reg);
    for (let i = 0; i < 4 && r.status === 401 && r.json.session; i++) {
      const done = r.json.completed || [];
      const flows = (r.json.flows || []).map((f) => f.stages || []);
      const flow = flows.find((st) => st.every((x) => ['m.login.registration_token', 'm.login.dummy'].indexOf(x) >= 0)) || flows[0] || [];
      const next = flow.find((x) => done.indexOf(x) < 0);
      if (!next) break;
      const auth = next === 'm.login.registration_token' ? { type: next, token: MX.mx_reg_token, session: r.json.session } : { type: next, session: r.json.session };
      r = await mxReq('POST', '/_matrix/client/v3/register', Object.assign({}, reg, { auth }));
    }
    if (r.status !== 200) { log('matrix kayit olmadi ' + local + ' (' + r.status + ' ' + (r.json.errcode || '') + ' ' + (r.json.error || '') + ')'); return null; }
    log('matrix hesap acildi ' + local);
  }
  const t = { user: r.json.user_id || user, token: r.json.access_token, device: r.json.device_id };
  mxTokens[cid] = t; mxSave();
  if (name) await mxReq('PUT', '/_matrix/client/v3/profile/' + encodeURIComponent(t.user) + '/displayname', { displayname: name }, t.token);
  return t;
}
function mxSend(ws, cid, name) {
  mxEnsure(cid, name).then((t) => {
    if (t) send(ws, { t: 'mx', hs: MX.mx_public || ('https://' + MX.mx_server), server: MX.mx_server, user: t.user, token: t.token });
  });
}

function log(m) { process.stdout.write(new Date().toISOString() + ' ' + m + '\n'); }

let people = [];
function loadPeople() {
  try { people = JSON.parse(fs.readFileSync(PEOPLE, 'utf8')); } catch (e) { people = []; }
  dropInvalid();
}
let keys = [];
function loadKeys() {
  try { const d = JSON.parse(fs.readFileSync(KEYS, 'utf8')); keys = Array.isArray(d.keys) ? d.keys : []; } catch (e) { keys = []; }
  dropInvalid();
}
// anahtari silinen ya da kisisi kaldirilan baglantilari kapat
function dropInvalid() {
  for (const c of clients.values()) {
    const ok = c.keyId ? keys.some((k) => k.id === c.keyId) : people.some((p) => p.id === c.pid);
    if (!ok) { try { c.ws.close(4001, 'anahtar kaldirildi'); } catch (e) { } }
  }
  broadcastList();
}
function eqTok(a, b) { return typeof a === 'string' && typeof b === 'string' && a.length === b.length && crypto.timingSafeEqual(Buffer.from(a), Buffer.from(b)); }
// anahtar -> {keyId, label} ya da eski kisi -> {pid, name}
function authKey(k) {
  const key = keys.find((x) => eqTok(x.key, k));
  if (key) return { keyId: key.id, label: key.label || '' };
  const p = people.find((x) => eqTok(x.token, k));
  if (p) return { pid: p.id, name: p.name, label: 'eski kişi linki' };
  return null;
}

let machines = {};
try { machines = JSON.parse(fs.readFileSync(MACHINES, 'utf8')) || {}; } catch (e) { machines = {}; }
let saveTimer = null;
function saveMachines() {
  if (saveTimer) return;
  saveTimer = setTimeout(() => {
    saveTimer = null;
    const cut = Date.now() - KEEP_DAYS * 86400000;
    for (const k of Object.keys(machines)) if ((machines[k].last || 0) < cut && !clients.has(k)) delete machines[k];
    try { fs.writeFileSync(MACHINES + '.tmp', JSON.stringify(machines, null, 1), { mode: 0o600 }); fs.renameSync(MACHINES + '.tmp', MACHINES); } catch (e) { log('kayit hata ' + e.message); }
  }, 1500);
}
function cleanName(v) { return String(v || '').replace(/[\u0000-\u001f]/g, '').trim().slice(0, 48); }
// Anahtar = bilgisayarin kalici kimligi (cid = mid)
const clients = new Map(); // cid -> {ws, cid, keyId|pid, name, host, user, session}
const sessions = new Map(); // sid -> {sid, viewer: cid, host: cid, state}

function send(ws, obj) { if (ws && ws.readyState === 1) { try { ws.send(JSON.stringify(obj)); } catch (e) { } } }
function hostLabel(host, user) { return host + (user ? ' · ' + user : ''); }
function peerList() {
  const out = [];
  for (const [cid, m] of Object.entries(machines)) {
    const c = clients.get(cid);
    out.push({ id: cid, name: (c ? c.name : m.name) || '?', online: !!c, busy: !!(c && c.session),
      host: hostLabel(c ? c.host : m.host || '', c ? c.user : m.user || '') });
  }
  return out.sort((a, b) => (b.online - a.online) || a.name.localeCompare(b.name, 'tr') || a.host.localeCompare(b.host, 'tr'));
}
function broadcastList() { const l = peerList(); for (const c of clients.values()) send(c.ws, { t: 'peers', peers: l }); }

function endSession(sid, reason) {
  const s = sessions.get(sid); if (!s) return;
  sessions.delete(sid);
  for (const cid of [s.viewer, s.host]) {
    const c = clients.get(cid);
    if (c && c.session === sid) { c.session = null; send(c.ws, { t: 'end', sid, reason: reason || 'bitti' }); }
  }
  log('oturum ' + sid + ' bitti (' + (reason || '') + ') ' + nameOf(s.viewer) + ' -> ' + nameOf(s.host));
  broadcastList();
}
function nameOf(cid) { const c = clients.get(cid); if (c) return c.name + (c.host ? ' (' + c.host + ')' : ''); const m = machines[cid]; return m ? m.name : cid; }

// Gecidin yonetim ekrani icin ic uclar (gecit tokeni basligi zorunlu)
// ---- Jitsi Meet: gorusme ve toplanti (JWT ile; misafir yalnizca link ile katilir) ----
function tasksUrl() { return cfg.tasks_url && cfg.tasks_ok_file && fs.existsSync(cfg.tasks_ok_file) ? cfg.tasks_url : ''; }
function meetOn() { return !!(cfg.meet_url && cfg.meet_secret && cfg.meet_ok_file && fs.existsSync(cfg.meet_ok_file)); }
function b64u(b) { return Buffer.from(b).toString('base64').replace(/=+$/, '').replace(/\+/g, '-').replace(/\//g, '_'); }
function meetJwt(name, cid) {
  const now = Math.floor(Date.now() / 1000);
  const head = b64u(JSON.stringify({ alg: 'HS256', typ: 'JWT' }));
  const body = b64u(JSON.stringify({ iss: cfg.meet_app, aud: cfg.meet_app, sub: '*', room: '*', nbf: now - 10, exp: now + 12 * 3600,
    context: { user: { name: String(name || 'AGFO'), id: String(cid || ''), moderator: 'true', affiliation: 'owner' } }, moderator: true }));
  const sig = b64u(crypto.createHmac('sha256', cfg.meet_secret).update(head + '.' + body).digest());
  return head + '.' + body + '.' + sig;
}
function meetRoom() { return 'agfo' + crypto.randomBytes(6).toString('hex'); }
function meetUrl(room, c, skipPrejoin) {
  return cfg.meet_url + '/' + room + '?jwt=' + meetJwt(c.name, c.cid) + (skipPrejoin ? '#config.prejoinConfig.enabled=false' : '');
}
function cleanRoom(r) { r = String(r || ''); return /^agfo[a-f0-9]{12}$/.test(r) ? r : null; }

function internal(req) { return eqTok(String(req.headers['x-agfo-internal'] || ''), String(cfg.token || '')); }
const server = http.createServer((req, res) => {
  if (req.url === '/hub/healthz') { res.writeHead(200, { 'Content-Type': 'text/plain' }); return res.end('ok ' + clients.size + ' ' + sessions.size); }
  if (req.url === '/hub/internal/list' && internal(req)) {
    const rows = Object.entries(machines).map(([cid, m]) => {
      const c = clients.get(cid);
      return { id: cid, name: c ? c.name : m.name, host: c ? c.host : m.host, user: c ? c.user : m.user, ver: c ? c.ver : m.ver,
        ip: c ? c.ip : m.ip, key: m.key || '', online: !!c, busy: !!(c && c.session), last: c ? Date.now() : m.last };
    });
    res.writeHead(200, { 'Content-Type': 'application/json' }); return res.end(JSON.stringify(rows));
  }
  const fm = req.url.match(/^\/hub\/internal\/forget\/([A-Za-z0-9%._-]{1,300})$/);
  if (fm && req.method === 'POST' && internal(req)) {
    const cid = decodeURIComponent(fm[1]); const c = clients.get(cid);
    if (c) { try { c.ws.close(4001, 'silindi'); } catch (e) { } }
    delete machines[cid]; saveMachines(); broadcastList();
    res.writeHead(200, { 'Content-Type': 'application/json' }); return res.end('{"ok":true}');
  }
  res.writeHead(404); res.end();
});
const wss = new WS.Server({ server, path: '/hub', maxPayload: MAX_FRAME });

// Dogrudan TLS portu: web sunucusundan (OLS) gecmez; OLS yeniden baslatmalari baglantiyi koparmaz.
// Istemci once bunu dener, olmazsa https://<embed>/hub yoluna doner.
let wssDirect = null;
const DIRECT_PORT = parseInt(cfg.hub_direct_port || 0, 10);
const DIRECT_URL = DIRECT_PORT && cfg.public_url ? 'wss://' + new URL(cfg.public_url).hostname + ':' + DIRECT_PORT + '/hub' : '';
if (DIRECT_PORT && cfg.cert && cfg.key) {
  try {
    const https = require('https');
    const tls = https.createServer({ cert: fs.readFileSync(cfg.cert), key: fs.readFileSync(cfg.key) }, (req, res) => { res.writeHead(404); res.end(); });
    wssDirect = new WS.Server({ server: tls, path: '/hub', maxPayload: MAX_FRAME });
    wssDirect.on('connection', (ws, req) => { ws.agfoDirect = true; delete req.headers['x-forwarded-for']; wss.emit('connection', ws, req); });
    tls.on('error', (e) => log('dogrudan port hata ' + e.message));
    tls.listen(DIRECT_PORT, cfg.bind || '0.0.0.0', () => log('dogrudan baglanti ' + DIRECT_URL));
  } catch (e) { log('dogrudan port acilamadi ' + e.message); wssDirect = null; }
}

wss.on('connection', (ws, req) => {
  let me = null;
  const ip = String(req.headers['x-forwarded-for'] || req.socket.remoteAddress || '').split(',').pop().trim();
  const helloTimer = setTimeout(() => { if (!me) ws.close(4000, 'kimlik yok'); }, 15000);
  ws.isAlive = true;
  ws.on('pong', () => { ws.isAlive = true; });

  ws.on('message', (data, isBinary) => {
    if (isBinary) {
      // ekran karesi: yalnizca oturumdaki ekran sahibinden izleyiciye
      if (!me || !me.session) return;
      const s = sessions.get(me.session);
      if (!s || s.state !== 'live' || s.host !== me.cid) return;
      const v = clients.get(s.viewer);
      if (v && v.ws.readyState === 1) v.ws.send(data, { binary: true });
      return;
    }
    let m; try { m = JSON.parse(data); } catch (e) { return; }
    if (!me) {
      if (m.t !== 'hello') return;
      const a = authKey(m.key || m.token);
      if (!a) { log('red ' + ip); send(ws, { t: 'error', msg: 'Gecersiz anahtar' }); return ws.close(4003, 'anahtar'); }
      clearTimeout(helloTimer);
      const host = cleanName(m.host).slice(0, 64), user = cleanName(m.user);
      const mid = /^[A-Za-z0-9-]{8,64}$/.test(String(m.mid || '')) ? String(m.mid) : null;
      // eski istemci (kimliksiz): kisi + bilgisayar adi
      const cid = mid || ('eski:' + (a.pid || a.keyId) + ':' + host.toLowerCase());
      const name = cleanName(m.name) || (machines[cid] && machines[cid].name) || a.name || user || host || 'Bilgisayar';
      // bilgisayar kimligi: ilk gelen gizli anahtar kaydedilir, sonra ayni kimlikle baska cihaz baglanamaz
      const sec = /^[A-Za-z0-9]{32,128}$/.test(String(m.sec || '')) ? String(m.sec) : null;
      const sh = sec ? crypto.createHash('sha256').update(sec).digest('hex') : null;
      const prevSh = mid && machines[cid] ? machines[cid].sh : null;
      if (prevSh && sh !== prevSh) { log('kimlik reddi ' + cid + ' ' + ip); send(ws, { t: 'error', msg: 'Bu bilgisayar kimliği başka bir cihaza ait' }); return ws.close(4005, 'kimlik'); }
      const old = clients.get(cid); // ayni bilgisayar yeniden baglandi: eski baglanti kapanir
      if (old) { clients.delete(cid); try { old.ws.close(4002, 'yeniden baglanildi'); } catch (e) { } if (old.session) endSession(old.session, 'yeniden baglanti'); }
      me = { ws, cid, keyId: a.keyId || null, pid: a.pid || null, name, host, user, ip, ver: String(m.ver || '').slice(0, 16), session: null, verified: !!(mid && sh) };
      clients.set(cid, me);
      machines[cid] = { name, host, user, ver: me.ver, ip, key: a.label, last: Date.now(), sh: prevSh || (mid ? sh : null) || undefined };
      saveMachines();
      log('giris ' + name + ' (' + host + (user ? '/' + user : '') + ', ' + ip + ', ' + me.ver + ', ' + a.label + ')');
      send(ws, { t: 'welcome', me: { id: cid, name }, cv: clientVersion(), meet: meetOn(), tasks: tasksUrl(), direct: wssDirect ? DIRECT_URL : '' });
      if (MX && m.mx) mxSend(ws, cid, name);
      broadcastList();
      return;
    }
    switch (m.t) {
      case 'request': { // izleyici -> ekran sahibine istek
        const target = clients.get(String(m.to || ''));
        if (!target) return send(ws, { t: 'answer', ok: false, msg: 'Kişi çevrimiçi değil' });
        if (target === me) return send(ws, { t: 'answer', ok: false, msg: 'Kendinize bağlanamazsınız' });
        if (me.session || target.session) return send(ws, { t: 'answer', ok: false, msg: 'Kişi şu an başka bir oturumda' });
        const kind = ['screen', 'files', 'shell'].indexOf(m.kind) >= 0 ? m.kind : 'screen';
        const sid = crypto.randomBytes(8).toString('hex');
        sessions.set(sid, { sid, viewer: me.cid, host: target.cid, state: 'ask', kind });
        me.session = sid; target.session = sid;
        // verified: istek yapan bilgisayar kimligini gizli anahtariyla kanitladi (guvenilir bilgisayar icin sart)
        send(target.ws, { t: 'incoming', sid, kind, from: { id: me.cid, name: me.name, verified: !!me.verified } });
        send(ws, { t: 'waiting', sid, kind, to: { id: target.cid, name: target.name } });
        log('istek ' + kind + ' ' + nameOf(me.cid) + ' -> ' + nameOf(target.cid));
        setTimeout(() => { const s = sessions.get(sid); if (s && s.state === 'ask') endSession(sid, 'yanıt yok'); }, 45000);
        return broadcastList();
      }
      case 'answer': { // ekran sahibi -> izin
        const s = sessions.get(String(m.sid || ''));
        if (!s || s.host !== me.cid || s.state !== 'ask') return;
        const v = clients.get(s.viewer);
        if (!m.accept) { send(v && v.ws, { t: 'answer', ok: false, sid: s.sid, msg: me.name + ' bağlantıyı reddetti' }); return endSession(s.sid, 'reddedildi'); }
        s.state = 'live';
        log('kabul ' + nameOf(s.viewer) + ' -> ' + nameOf(me.cid));
        send(v && v.ws, { t: 'answer', ok: true, sid: s.sid, kind: s.kind, peer: { id: me.cid, name: me.name } });
        send(ws, { t: 'start', sid: s.sid, kind: s.kind, peer: { id: s.viewer, name: v ? v.name : nameOf(s.viewer), verified: !!(v && v.verified) } });
        return;
      }
      case 'in': case 'ack': { // izleyici -> ekran sahibi (girdi, kare onayi)
        const s = me.session && sessions.get(me.session);
        if (!s || s.state !== 'live' || s.viewer !== me.cid) return;
        const h = clients.get(s.host); if (h) send(h.ws, m);
        return;
      }
      case 'info': { // ekran sahibi -> izleyici (ekran boyutu vb.)
        const s = me.session && sessions.get(me.session);
        if (!s || s.state !== 'live' || s.host !== me.cid) return;
        const v = clients.get(s.viewer); if (v) send(v.ws, m);
        return;
      }
      case 'op': { // dosya/komut (ekran oturumunda da: yan panel, pano dosyalari): izleyici -> karsi bilgisayar
        const s = me.session && sessions.get(me.session);
        if (!s || s.state !== 'live' || s.viewer !== me.cid) return;
        const h = clients.get(s.host); if (h) send(h.ws, m);
        return;
      }
      case 'opr': { // dosya/komut oturumu: karsi bilgisayar -> izleyici
        const s = me.session && sessions.get(me.session);
        if (!s || s.state !== 'live' || s.host !== me.cid) return;
        const v = clients.get(s.viewer); if (v) send(v.ws, m);
        return;
      }
      case 'call': { // goruntulu arama: arayan ve aranan icin ayri giris linki
        if (!meetOn()) return send(ws, { t: 'error', msg: 'Görüşme sunucusu hazır değil' });
        const target = clients.get(String(m.to || ''));
        if (!target || target === me) return send(ws, { t: 'error', msg: 'Kişi çevrimiçi değil' });
        const room = meetRoom();
        log('arama ' + me.name + ' -> ' + target.name);
        send(target.ws, { t: 'call', room, from: { id: me.cid, name: me.name }, url: meetUrl(room, target, true) });
        send(ws, { t: 'callurl', room, to: { id: target.cid, name: target.name }, url: meetUrl(room, me, true) });
        return;
      }
      case 'callreply': { // aranan reddetti
        const target = clients.get(String(m.to || ''));
        if (target) send(target.ws, { t: 'callreply', room: cleanRoom(m.room), ok: !!m.ok, from: { id: me.cid, name: me.name } });
        return;
      }
      case 'meet': { // yeni toplanti: kendi giris linki + misafir linki
        if (!meetOn()) return send(ws, { t: 'error', msg: 'Görüşme sunucusu hazır değil' });
        const room = meetRoom();
        log('toplanti ' + me.name + ' ' + room);
        send(ws, { t: 'meeturl', room, url: meetUrl(room, me, false), guest: cfg.meet_url + '/' + room });
        return;
      }
      case 'meetinvite': { // toplantiya bilgisayar davet et
        const room = cleanRoom(m.room);
        if (!room || !meetOn()) return;
        for (const id of [].concat(m.to || []).slice(0, 50)) {
          const target = clients.get(String(id));
          if (target && target !== me) send(target.ws, { t: 'meetinvite', room, from: { id: me.cid, name: me.name }, url: meetUrl(room, target, false) });
        }
        return;
      }
      case 'msg': { // izinsiz mesaj (oturum gerekmez)
        const target = clients.get(String(m.to || ''));
        const text = String(m.text || '').slice(0, 4000);
        if (!text) return;
        if (!target) return send(ws, { t: 'error', msg: 'Mesaj gönderilemedi: bilgisayar çevrimdışı' });
        send(target.ws, { t: 'msg', text, from: { id: me.cid, name: me.name } });
        log('mesaj ' + nameOf(me.cid) + ' -> ' + nameOf(target.cid));
        return;
      }
      case 'fx': { // izinsiz dosya gonderme (parcali; oturum gerekmez)
        const target = clients.get(String(m.to || ''));
        if (!target) { if (m.o === 'start') send(ws, { t: 'error', msg: 'Dosya gönderilemedi: bilgisayar çevrimdışı' }); return; }
        const out = Object.assign({}, m, { from: { id: me.cid, name: me.name } }); delete out.to;
        if (m.o === 'start') log('dosya ' + nameOf(me.cid) + ' -> ' + nameOf(target.cid) + ' (' + (Number(m.size) || 0) + ' bayt)');
        send(target.ws, out);
        return;
      }
      case 'end': if (me.session) endSession(me.session, me.name + ' bitirdi'); return;
      case 'rename': { // bilgisayarin gorunen adi
        const n = cleanName(m.name); if (!n) return;
        me.name = n; if (machines[me.cid]) machines[me.cid].name = n; saveMachines();
        if (MX && mxTokens[me.cid]) { const tk = mxTokens[me.cid]; mxReq('PUT', '/_matrix/client/v3/profile/' + encodeURIComponent(tk.user) + '/displayname', { displayname: n }, tk.token); }
        log('ad ' + me.host + ' -> ' + n);
        send(ws, { t: 'welcome', me: { id: me.cid, name: n }, cv: clientVersion(), meet: meetOn() });
        return broadcastList();
      }
      case 'ping': return send(ws, { t: 'pong' });
    }
  });

  ws.on('close', (code, reason) => {
    clearTimeout(helloTimer);
    if (me && clients.get(me.cid) === me) {
      clients.delete(me.cid);
      if (machines[me.cid]) { machines[me.cid].last = Date.now(); saveMachines(); }
      if (me.session) endSession(me.session, me.name + ' çevrimdışı oldu');
      log('cikis ' + me.name + ' kod=' + code + (ws.agfoPingLost ? ' ping-yanitsiz' : '') + (ws.agfoDirect ? ' dogrudan' : ' web') + (reason && reason.length ? ' ' + String(reason).slice(0, 80) : ''));
      broadcastList();
    }
  });
  ws.on('error', () => { });
});

// olu baglantilari temizle
setInterval(() => {
  for (const ws of [...wss.clients, ...(wssDirect ? wssDirect.clients : [])]) {
    if (!ws.isAlive) { ws.agfoPingLost = true; try { ws.terminate(); } catch (e) { } continue; }
    ws.isAlive = false; try { ws.ping(); } catch (e) { }
  }
}, 30000);

loadPeople();
loadKeys();
fs.watchFile(PEOPLE, { interval: 2000 }, loadPeople);
fs.watchFile(KEYS, { interval: 2000 }, loadKeys);
// hub artik her kurulumda yeniden baslamiyor: yeni program surumu gelince bagli programlara bildir
let cvAnnounced = clientVersion();
fs.watchFile(path.join(cfg.client_dir || '/opt/agfo-remote/client', 'src', 'Program.cs'), { interval: 5000 }, () => {
  const v = clientVersion();
  if (!v || v === cvAnnounced) return;
  cvAnnounced = v;
  log('yeni program surumu ' + v + ', bagli programlara bildiriliyor');
  for (const c of clients.values()) send(c.ws, { t: 'welcome', me: { id: c.cid, name: c.name }, cv: v, meet: meetOn(), tasks: tasksUrl(), direct: wssDirect ? DIRECT_URL : '' });
});
server.listen(PORT, '127.0.0.1', () => log('AGFO Remote Hub 127.0.0.1:' + PORT));
