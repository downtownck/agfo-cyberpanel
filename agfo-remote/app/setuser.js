// AGFO Remote: yonetici hesabini e-posta dogrulamasina ayarlar.
// MeshCentral DURDURULMUSKEN calistirilir (kullanicilar bellekte tutulur).
//   node setuser.js <mc-dizini> <kullanici> <e-posta>
// - e-posta adresi yazilir ve dogrulanmis sayilir
// - e-posta ile 2FA acilir (otpekey)
// - uygulama (TOTP) ve yedek kodlar kaldirilir
'use strict';
const path = require('path');
const [mcDir, user, email] = process.argv.slice(2);
if (!mcDir || !user || !email || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
  console.error('kullanim: setuser.js <mc-dizini> <kullanici> <e-posta>');
  process.exit(2);
}
const Datastore = require(path.join(mcDir, 'node_modules', '@seald-io', 'nedb'));
const db = new Datastore({ filename: path.join(mcDir, 'meshcentral-data', 'meshcentral.db'), autoload: false });

(async () => {
  await db.loadDatabaseAsync();
  const id = 'user//' + user.toLowerCase();
  const doc = await db.findOneAsync({ _id: id });
  if (!doc) { console.error('kullanici yok: ' + id); process.exit(3); }
  await db.updateAsync({ _id: id }, {
    $set: { email: email.toLowerCase(), emailVerified: true, otpekey: {} },
    $unset: { otpsecret: true, otpkeys: true },
  }, {});
  await db.compactDatafileAsync();
  console.log('e-posta dogrulamasi ayarlandi: ' + id + ' -> ' + email.toLowerCase() +
    (doc.otpsecret ? ' (uygulama 2FA kaldirildi)' : ''));
})().catch((e) => { console.error(e && e.message ? e.message : e); process.exit(1); });
