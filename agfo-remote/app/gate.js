// AGFO Remote giris gecidi.
// CyberPanel ve Domain Center menulerindeki sabit token'li linki dogrular,
// her tiklamada MeshCentral icin 60 dakikalik, TEK KULLANIMLIK bir giris jetonu
// uretir ve panele yonlendirir. Yalnizca Node.js cekirdek modulleri.
'use strict';
const fs = require('fs');
const https = require('https');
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
  return (req.socket.remoteAddress || '').replace(/^::ffff:/, '');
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

function log(msg) {
  process.stdout.write(new Date().toISOString() + ' ' + msg + '\n');
}

const server = https.createServer({
  cert: fs.readFileSync(cfg.cert),
  key: fs.readFileSync(cfg.key),
  minVersion: 'TLSv1.2',
}, (req, res) => {
  const url = new URL(req.url, 'https://gate.local');
  if (req.method !== 'GET') return send(res, 405);
  if (url.pathname === '/healthz') return send(res, 200, 'ok');
  if (url.pathname !== '/' && url.pathname !== '/go') return send(res, 404);

  const ip = clientIp(req);
  if (allow.size && !allow.has(ip)) return send(res, 404);
  const f = fails.get(ip);
  if (f && f.until > Date.now()) return send(res, 429, 'Cok fazla hatali deneme');

  const t = Buffer.from(url.searchParams.get('t') || '', 'utf8');
  const ok = t.length === tokenBuf.length && crypto.timingSafeEqual(t, tokenBuf);
  if (!ok) {
    const n = (f && f.until <= Date.now() && f.n >= MAX_FAIL) ? 1 : ((f ? f.n : 0) + 1);
    fails.set(ip, { n, until: n >= MAX_FAIL ? Date.now() + LOCK_MS : 0 });
    log('red ' + ip + ' (' + n + ')');
    return send(res, 404);
  }
  fails.delete(ip);
  const target = cfg.mesh_url + '?key=' + encodeURIComponent(cfg.login_key) +
    '&login=' + encodeURIComponent(meshCookie(cfg.user));
  log('giris ' + ip + ' -> ' + cfg.user);
  send(res, 302, '', { Location: target });
});

server.headersTimeout = 10000;
server.requestTimeout = 15000;
server.listen(cfg.port, cfg.bind || '0.0.0.0', () => log('AGFO Remote gecidi ' + cfg.port + ' portunda'));
