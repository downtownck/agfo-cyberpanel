# Changelog — agfo-mail-gate

## 1.3.1 — 2026-12-29
- `rule_create` catch-all: kural Purelymail'de boş bir "tam adres" olarak açılıyor ve hiçbir maili yakalamıyordu; artık kutusu olmayan bütün adresleri yakalar.

## 1.3.0 — 2026-12-27
- Purelymail kullanıcı ayrıntıları: `user` (ayarlar ve sıfırlama yöntemleri), `user_set` (2FA, şifre sıfırlama, arama dizini), `rename`, `reset_add`, `reset_delete`.
- `app_password` / `app_password_delete`: uygulama şifresi (bir kez döner, saklanmaz ve kayda yazılmaz).
- `domain_set` (alan adı ayarları) ve `credit` (hesap bakiyesi; yalnız tüm alan adları yetkili istemci).
- Purelymail'in `deleteDomain` işlemi bilerek yoktur: alan adıyla birlikte bütün kullanıcıları siler.
- 1.2.0'ın tüm işlemleri korunur.

## 1.2.0 — 2026-12-04
- Alan adı işlemleri: `domain_status` (Purelymail DNS denetimi: MX/SPF/DKIM/DMARC), `recheck` (DNS'i yeniden denetlet), `ownership_code`, `add_domain` (yalnız tüm alan adları yetkili istemci).
- Yönlendirme kuralları: `rules`, `rule_create` (takma ad, önek, catch-all), `rule_delete` (kuralın alan adına ait olduğu doğrulanır).

## 1.1.0 — 2026-12-04
- `client-add --all-domains`: istemci hesaptaki tüm Purelymail alan adlarında çalışır (listDomains, 5 dk önbellek); yeni alan adı eklenince otomatik kapsama girer.
- Yeni işlem `domains`: istemcinin yönetebildiği alan adları.
- `client-add --key-file <yol>`: istemci anahtarı ekrana basılmadan 0600 dosyaya yazılır.

## 1.0.0 — 2026-12-01
- İlk sürüm: Purelymail API anahtarını yalnız servis kullanıcısının okuyabildiği dosyada tutan yerel servis (127.0.0.1:18127).
- İstemci başına anahtar ve alan adı sınırı; listeleme yalnız istemcinin alan adlarını döndürür.
- İşlemler: list, create, delete, password. Korumalı adresler silinemez.
- Denetim kaydı: /var/lib/agfo/mail-gate/audit.log (istemci, WordPress kullanıcısı, işlem, adres).
- CLI: token-set, client-add, client-list, client-remove, status.
- Manifeste dayalı kaldırma; AGFO_KEEP_CONFIG / AGFO_UNINSTALL_BACKUP / AGFO_PURGE_ARCHIVE.
