# Changelog — agfo-mail-gate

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
