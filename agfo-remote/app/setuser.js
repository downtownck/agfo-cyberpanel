// AGFO Remote: yonetici hesabini secilen dogrulama yontemine ayarlar.
// MeshCentral DURDURULMUSKEN calistirilir (kullanicilar bellekte tutulur).
//   node setuser.js <mc-dizini> <kullanici> <e-posta> <off|email|app>
//   off   : e-posta kodu kapatilir (uygulama kaydi korunur; sunucu ayari 2FA'yi tumden kapatir)
//   email : e-posta yazilir/dogrulanir, e-posta kodu acilir, uygulama kaydi kaldirilir
//   app   : e-posta kodu kapatilir; uygulama MeshCentral > My Account'tan kurulur
'use strict';
const path = require('path');
const [mcDir, user, email, mode] = process.argv.slice(2);
const okEmail = /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email || '');
if (!mcDir || !user || ['off', 'email', 'app'].indexOf(mode) < 0 || (mode === 'email' && !okEmail)) {
  console.error('kullanim: setuser.js <mc-dizini> <kullanici> <e-posta> <off|email|app>');
  process.exit(2);
}
const Datastore = require(path.join(mcDir, 'node_modules', '@seald-io', 'nedb'));
const db = new Datastore({ filename: path.join(mcDir, 'meshcentral-data', 'meshcentral.db'), autoload: false });

(async () => {
  await db.loadDatabaseAsync();
  const id = 'user//' + user.toLowerCase();
  const doc = await db.findOneAsync({ _id: id });
  if (!doc) { console.error('kullanici yok: ' + id); process.exit(3); }
  const set = {}, unset = {};
  if (okEmail) { set.email = email.toLowerCase(); set.emailVerified = true; }
  if (mode === 'email') { set.otpekey = {}; unset.otpsecret = true; unset.otpkeys = true; }
  else { unset.otpekey = true; }
  const upd = {};
  if (Object.keys(set).length) upd.$set = set;
  if (Object.keys(unset).length) upd.$unset = unset;
  await db.updateAsync({ _id: id }, upd, {});
  await db.compactDatafileAsync();
  console.log('dogrulama: ' + mode + ' (' + id + (okEmail ? ', ' + email.toLowerCase() : '') + ')');
})().catch((e) => { console.error(e && e.message ? e.message : e); process.exit(1); });
