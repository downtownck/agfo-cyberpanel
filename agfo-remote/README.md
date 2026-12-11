# AGFO Remote

MeshCentral tabanlı uzaktan yönetim. AGFO'nun Windows PC'leri için ekran kontrolü,
dosya transferi, uzak PowerShell/CMD ve donanım/yazılım envanteri sağlar.

| | |
|---|---|
| Sunucu | Netcup (agfocert.net) |
| Port | 8831 (web paneli ve ajan bağlantısı, HTTPS) |
| Altyapı | MeshCentral (Apache 2.0) + kendi dizininde Node.js LTS |
| Menü | CyberPanel → AGFO Remote (yalnızca CyberPanel yöneticisi) |

## Kurulum

ZIP'i Package Runner'a yükleyip çalıştırın ya da:

```bash
bash install.sh
```

İsteğe bağlı ortam değişkenleri: `AGFO_RMT_PORT`, `AGFO_RMT_HOST`, `AGFO_RMT_CERT`,
`AGFO_RMT_KEY`, `AGFO_RMT_ALLOW_IPS`, `AGFO_RMT_NODE_MAJOR`, `AGFO_RMT_MC_VERSION`,
`AGFO_RMT_ADMIN_EMAIL`.

İlk kurulumda yönetici şifresi `/root/agfo-remote-credentials.txt` dosyasına yazılır.
İlk girişte 2FA (TOTP) kurulumu zorunludur.

## Güvenlik

- Panel adresi giriş anahtarı (`?key=…`) olmadan 404 döner; anahtar `config/config.json` içindedir.
- Zorunlu 2FA, yeni hesap kaydı kapalı, `AGFO_RMT_ALLOW_IPS` ile panel girişi IP'ye bağlanabilir (ajanları etkilemez).
- Uzak masaüstü açıkken kullanıcının ekranında "AGFO Remote" gizlilik çubuğu görünür.

## Bilgisayar ekleme

Panel → "Yeni cihaz grubu" → "Ajan kur" → Windows → indirilen `agforemote` kurulum dosyası PC'de yönetici olarak çalıştırılır.

## Kaldırma

```bash
bash /opt/agfo-remote/uninstall.sh                       # tam kaldırma
AGFO_KEEP_CONFIG=1 bash /opt/agfo-remote/uninstall.sh    # cihaz/kullanıcı verisini bırak
AGFO_UNINSTALL_BACKUP=1 bash /opt/agfo-remote/uninstall.sh
```

PC'lerdeki ajanlar bu betikle kaldırılmaz; önce panelden kaldırın.
