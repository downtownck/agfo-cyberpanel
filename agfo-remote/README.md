# AGFO Remote

MeshCentral tabanlı uzaktan yönetim. AGFO'nun Windows PC'leri için ekran kontrolü,
dosya transferi, uzak PowerShell/CMD ve donanım/yazılım envanteri sağlar.

| | |
|---|---|
| Sunucu | Netcup (agfocert.net) |
| Port | 8831 (web paneli ve ajan bağlantısı), 8832 (giriş geçidi) — HTTPS |
| Altyapı | MeshCentral (Apache 2.0) + kendi dizininde Node.js LTS |
| Menü | CyberPanel → AGFO Remote / AGFO Remote Ayarlar (yalnızca yönetici), AGFO Domain Center → Remote / Remote Ayarlar |

## Kurulum

ZIP'i Package Runner'a yükleyip çalıştırın ya da:

```bash
bash install.sh
```

İsteğe bağlı ortam değişkenleri: `AGFO_RMT_PORT`, `AGFO_RMT_HOST`, `AGFO_RMT_CERT`,
`AGFO_RMT_KEY`, `AGFO_RMT_ALLOW_IPS`, `AGFO_RMT_NODE_MAJOR`, `AGFO_RMT_MC_VERSION`,
`AGFO_RMT_ADMIN_EMAIL`, `AGFO_RMT_GATE_PORT`, `AGFO_RMT_GATE_USER`.

İlk kurulumda yönetici şifresi `/root/agfo-remote-credentials.txt` dosyasına yazılır.
Doğrulama varsayılan olarak kapalıdır; yöntem, kod adresi ve e-posta hesabı **AGFO Remote Ayarlar** ekranından seçilir.

## Token'lı giriş

Menülerdeki link `https://agfocert.net:8832/?t=…` adresine gider. Geçit token'ı doğrular,
her tıklamada 60 dakikalık tek kullanımlık MeshCentral jetonu üretir ve panele yönlendirir;
şifre ve 2FA sorulmaz. Geçit token'ı `config/config.json` → `gate.token` içindedir.

## Domain Center içinde

`https://remote.agfo.net.tr` OpenLiteSpeed vekiliyle yayınlanır: `/go` ve `/ayarlar` geçide, geri kalanı
MeshCentral'a. Domain Center menüsündeki Remote ve Remote Ayarlar bu adresten çerçevede açılır.

## Güvenlik

- Panel adresi giriş anahtarı (`?key=…`) olmadan 404 döner; anahtar `config/config.json` içindedir.
- Doğrulama yöntemi Ayarlar ekranından, yeni hesap kaydı kapalı, `AGFO_RMT_ALLOW_IPS` ile panel girişi IP'ye bağlanabilir (ajanları etkilemez).
- Uzak masaüstü açıkken kullanıcının ekranında "AGFO Remote" gizlilik çubuğu görünür.

## AGFO Remote uygulaması (kendi istemcimiz)

1. Ayarlar → Kişiler'den kişileri ekleyin; her kişinin linki listede.
2. Kişi linki açar, **Paketi indir** → `AGFO-Remote.zip`. ZIP'i çıkarır, `kur.bat`'a çift tıklar.
   Program o bilgisayarda derlenir (`csc.exe`, .NET Framework 4), kurulur ve açılır.
3. Uygulamada ekip ve çevrimiçi durumu görünür; çift tıklayınca karşı tarafa izin sorulur.

Kaynak `client/` klasöründe; sunucu tarafı `app/hub.js` (`agfo-remote-hub`, 127.0.0.1:18132 → `wss://remote.agfo.net.tr/hub`).

## Kodla bağlanma

1. Ayarlar → Kişiler: "Ad Soyad; e-posta" satırlarını yapıştırıp Ekle. Her kişinin linki listede.
2. Kişi linki açar, programı indirip çalıştırır (Connect), ekrandaki 6 haneli kodu söyler.
3. Bağlan ekranında kodu girin; masaüstü açılır.

## Bilgisayar ekleme

Kalıcı kurulum gerekmez: cihaz grubunda **Davet** ile süreli bağlantı oluşturun; karşı taraf
indirdiği ajanda **Connect** (kurmadan bağlan) seçer, pencere kapanınca bağlantı biter.

Kalıcı kurulum için:

Panel → "Yeni cihaz grubu" → "Ajan kur" → Windows → indirilen `agforemote` kurulum dosyası PC'de yönetici olarak çalıştırılır.

## Kaldırma

```bash
bash /opt/agfo-remote/uninstall.sh                       # tam kaldırma
AGFO_KEEP_CONFIG=1 bash /opt/agfo-remote/uninstall.sh    # cihaz/kullanıcı verisini bırak
AGFO_UNINSTALL_BACKUP=1 bash /opt/agfo-remote/uninstall.sh
```

PC'lerdeki ajanlar bu betikle kaldırılmaz; önce panelden kaldırın.

## Mesajlaşma (Matrix)

Continuwuity, AGFO Remote ile birlikte kurulur (`AGFO_RMT_MATRIX=0` kapatır). Sunucu adı `remote.agfo.net.tr`, iç port 18133, dış adres `https://remote.agfo.net.tr/_matrix`. Federasyon kapalı; hesapları hub açar.
