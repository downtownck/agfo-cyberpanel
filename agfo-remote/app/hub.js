// AGFO Remote Hub — kendi istemcimiz (AGFORemote.exe) icin bulusma ve aktarma sunucusu.
// Kisi listesi + cevrimici durum, baglanti istegi -> izin, ekran (ikili) ve girdi (JSON) aktarimi.
// Kimlik: geçidin kisi listesindeki (people.json) kisiye ozel token.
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

function log(m) { process.stdout.write(new Date().toISOString() + ' ' + m + '\n'); }

let people = [];
function loadPeople() {
  try { people = JSON.parse(fs.readFileSync(PEOPLE, 'utf8')); } catch (e) { people = []; }
  // silinen kisinin baglantisini kapat
  for (const c of clients.values()) {
    if (!people.some((p) => p.id === c.pid)) { try { c.ws.close(4001, 'silindi'); } catch (e) { } }
  }
  broadcastList();
}
// Bir kisi birden fazla bilgisayardan baglanabilir: anahtar = kisi id + bilgisayar adi (cid)
const clients = new Map(); // cid -> {ws, cid, pid, name, host, session}
const sessions = new Map(); // sid -> {sid, viewer: cid, host: cid, state}

function send(ws, obj) { if (ws && ws.readyState === 1) { try { ws.send(JSON.stringify(obj)); } catch (e) { } } }
function personById(id) { return people.find((p) => p.id === id); }
function peerList() {
  const out = [];
  for (const p of people) {
    const conns = [...clients.values()].filter((c) => c.pid === p.id);
    if (!conns.length) out.push({ id: p.id, name: p.name, email: p.email || '', online: false, busy: false, host: '' });
    for (const c of conns) out.push({ id: c.cid, name: p.name, email: p.email || '', online: true, busy: !!c.session, host: c.host });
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
function nameOf(cid) { const c = clients.get(cid); if (c) return c.name + (c.host ? ' (' + c.host + ')' : ''); const p = personById(cid); return p ? p.name : cid; }

const server = http.createServer((req, res) => {
  if (req.url === '/hub/healthz') { res.writeHead(200, { 'Content-Type': 'text/plain' }); return res.end('ok ' + clients.size); }
  res.writeHead(404); res.end();
});
const wss = new WS.Server({ server, path: '/hub', maxPayload: MAX_FRAME });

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
      const p = people.find((x) => typeof m.token === 'string' && x.token.length === m.token.length &&
        crypto.timingSafeEqual(Buffer.from(x.token), Buffer.from(m.token)));
      if (!p) { log('red ' + ip); send(ws, { t: 'error', msg: 'Gecersiz anahtar' }); return ws.close(4003, 'anahtar'); }
      clearTimeout(helloTimer);
      const host = String(m.host || '').slice(0, 64);
      const cid = p.id + '|' + host.toLowerCase();
      const old = clients.get(cid); // ayni kisi + ayni bilgisayar: eski baglanti kapanir
      if (old) { clients.delete(cid); try { old.ws.close(4002, 'yeniden baglanildi'); } catch (e) { } if (old.session) endSession(old.session, 'yeniden baglanti'); }
      me = { ws, cid, pid: p.id, name: p.name, host, ver: String(m.ver || ''), session: null };
      clients.set(cid, me);
      log('giris ' + p.name + ' (' + me.host + ', ' + ip + ', ' + me.ver + ')');
      send(ws, { t: 'welcome', me: { id: cid, name: p.name }, cv: clientVersion() });
      broadcastList();
      return;
    }
    switch (m.t) {
      case 'request': { // izleyici -> ekran sahibine istek
        const target = clients.get(String(m.to || ''));
        if (!target) return send(ws, { t: 'answer', ok: false, msg: 'Kişi çevrimiçi değil' });
        if (target === me) return send(ws, { t: 'answer', ok: false, msg: 'Kendinize bağlanamazsınız' });
        if (me.session || target.session) return send(ws, { t: 'answer', ok: false, msg: 'Kişi şu an başka bir oturumda' });
        const sid = crypto.randomBytes(8).toString('hex');
        sessions.set(sid, { sid, viewer: me.cid, host: target.cid, state: 'ask' });
        me.session = sid; target.session = sid;
        send(target.ws, { t: 'incoming', sid, from: { id: me.cid, name: me.name } });
        send(ws, { t: 'waiting', sid, to: { id: target.cid, name: target.name } });
        log('istek ' + nameOf(me.cid) + ' -> ' + nameOf(target.cid));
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
        send(v && v.ws, { t: 'answer', ok: true, sid: s.sid, peer: { id: me.cid, name: me.name } });
        send(ws, { t: 'start', sid: s.sid, peer: { id: s.viewer, name: v ? v.name : nameOf(s.viewer) } });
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
      case 'end': if (me.session) endSession(me.session, me.name + ' bitirdi'); return;
      case 'ping': return send(ws, { t: 'pong' });
    }
  });

  ws.on('close', () => {
    clearTimeout(helloTimer);
    if (me && clients.get(me.cid) === me) {
      clients.delete(me.cid);
      if (me.session) endSession(me.session, me.name + ' çevrimdışı oldu');
      log('cikis ' + me.name);
      broadcastList();
    }
  });
  ws.on('error', () => { });
});

// olu baglantilari temizle
setInterval(() => {
  for (const ws of wss.clients) {
    if (!ws.isAlive) { try { ws.terminate(); } catch (e) { } continue; }
    ws.isAlive = false; try { ws.ping(); } catch (e) { }
  }
}, 30000);

loadPeople();
fs.watchFile(PEOPLE, { interval: 2000 }, loadPeople);
server.listen(PORT, '127.0.0.1', () => log('AGFO Remote Hub 127.0.0.1:' + PORT));
