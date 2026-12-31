# AGFO CyberPanel Araçları

CyberPanel / OpenLiteSpeed sunucularında çalışan AGFO araçları. Hepsi **AGFO
Package Runner** ile kurulur: paketi yükleyin, `bash install.sh` çalıştırın.

Tüm araçların uyduğu kurallar: **[SPEC.md](SPEC.md)**. Geliştirme skill'i (Claude + ChatGPT): [skills/agfo-cyberpanel-dev](skills/agfo-cyberpanel-dev/).

Ortak tasarım kuralları:

* **Harici bağımlılık yok.** Hepsi yalnızca Python standart kütüphanesini
  kullanır — `pip install` yok, sanal ortam yok, derleme yok. Sunucudaki
  Python 3.8+ yeterlidir. (Dosya yöneticisi ayrıca CyberPanel'in zaten kurulu
  olan lsphp'sini kullanır.)
* **Kurulum tty istemez**, soru sormaz; tüm ayarlar ortam değişkeniyle verilir.
* **Yükseltmede ayarlar korunur:** panel şifresi, IP kilidi, API anahtarları, kayıtlı
  oturumlar ve sertifikalar aynı betikle yeniden kurulumda yerinde kalır.
* Her araç systemd servisi olarak çalışır, kendi kaldırma betiğiyle gelir.

| Araç | Sürüm | Ne yapar |
|---|---|---|
| [agfo-ssh-terminal](agfo-ssh-terminal/) | 1.3.3 | Tarayıcıdan PuTTY tarzı SSH terminali; root kabuğu, sekmeler, kayıtlı oturumlar |
| [agfo-ssh-menu](agfo-ssh-menu/) | 1.5.1 | CyberPanel kenar menüsünü düzenler: girdi ekler, günceller, siler |
| agfo-firewall-ai | — | Özel depo downtownck/agfosecurity içinde; `agfo-sec-update` ile güncellenir |
| [agfo-app-store](agfo-app-store/) | 1.2.3 | Uygulama kurma ve kaldırma (63 uygulama, sunucuda sağlık testi), AI destekli hata analizi ve katalog onarımı, Runner araçlarını yönetme, **CyberPanel menü editörü** |
| [agfo-file-manager](agfo-file-manager/) | 1.1.0 | Root yetkili web dosya yöneticisi: hızlı dosya servisi, AGFO Panel arayüzü, kod düzenleyici, sürükle-bırak yükleme, arşiv, izinler, çöp kutusu; Tiny File Manager ekranı da durur |
| [agfo-package-runner](agfo-package-runner/) | 3.1.1 | CyberPanel içi paket çalıştırıcı (`/package-runner/`); iki sunucuda aynı kod |
| [agfo-wp-backup](agfo-wp-backup/) | 1.1.2 | CyberPanel içi WordPress site yedeği (`/wp-backup/`), ilerleme çubuğu |
| [agfo-dns](agfo-dns/) | 1.4.3 | Poweradmin 4.4 LTS ile PowerDNS bölge düzenleme (port 8827) |
| [agfo-serp](agfo-serp/) | 1.0.0 | Google sonuçları sunucunun ülkesinden, gerçek tarayıcıyla (agspain; Tailscale, port 8890) |
| [agfo-uptime](agfo-uptime/) | 1.0.0 | Uptime Kuma ile sunucuları ve siteleri dışarıdan izleme (agspain; Tailscale, port 8443) |
| [agfo-domains](agfo-domains/) | 1.0.1 | DomainMOD ile alan adı portföyü: kayıt firması, bitiş tarihi, SSL (port 8830) |
| [agfo-mail-gate](agfo-mail-gate/) | 1.3.0 | Purelymail anahtarını sunucuda saklar; WordPress sitelerine ve Domain Center'a yalnız izin verilen (ya da tüm) alan adlarında hesap ekleme/kapatma/şifre izni verir (yalnız 127.0.0.1:18127) |
| [agfo-deploy-center](agfo-deploy-center/) | 2.21.0 | **AGFO WP Control Center** — Netcup: site sağlığı, iki sunucunun araçları tek ekranda, iki sunucudaki WordPress eklentilerinin envanteri, git + ZIP arşivi ve kurulu sitelere sıralı dağıtım (önce agfo.dev, sağlık kontrolü, otomatik geri alma) — port 8829 |
| [agfo-domain-manager](agfo-domain-manager/) | 0.6.2 | Netcup üzerinden iki sunucu yönetimi, doğrulanmış Tailscale SSH geçişi, mail şablonu, kalıcı iş kuyruğu ve DNS Sync (HTTPS 8825) |
| [agfo-remote](agfo-remote/) | 2.26.0 | AGFO Remote uygulaması (kendi istemcimiz: ekip anahtarı, bilgisayar listesi, ekran/dosya/komut satırı (izinli), mesaj ve dosya gönderme, otomatik güncelleme) + MeshCentral ile Windows PC yönetimi (Netcup, port 8831 + 8832 + 8833) |
| [agfo-records](agfo-records/) | 1.1.0 | **AGFO Kayıtlar** — bütün AGFO sitelerinin form kayıtları tek ekranda; AGFO Panel içinde sayfa, ekip için `is.agfo.net.tr/kayitlar/` (Netcup, iç port) |
| [agfo-docs](agfo-docs/) | 1.2.0 | **AGFO Belgeler** — web Word (.docx) editörü, SuperDoc 1.x (AGPL-3.0) tabanlı; sürüm geçmişi, öneri kipi, AGFO Panel AI motoruyla içerik/denetim/çeviri/sohbet, AI Manager ile sesli okuma (Netcup, port 8834) |

## Hızlı kurulum

```bash
# Web terminali (8822)
AGFO_SSH_DOMAIN=alanadiniz.com bash agfo-ssh-terminal/install.sh

# CyberPanel menüsüne bağlantı ekle
bash agfo-ssh-menu/install.sh

# Güvenlik duvarı paneli (8823) — CrowdSec'i de kurar
# Firewall AI: agfosecurity deposu -> agfo-sec-update apply firewall-ai

# Uygulama mağazası (8824) — alan adını CyberPanel sertifikasından kendisi bulur
bash agfo-app-store/install.sh

# Dosya yöneticisi (8826) — tüm sunucu, root yetkisiyle
AGFO_FM_ALLOW_IPS="sabit.ip.adresiniz" bash agfo-file-manager/install.sh

# Domain Manager (8825) — yalnız Netcup kurulumu; Hetzner mevcut SSH üzerinden yönetilir
bash agfo-domain-manager/install.sh

# Yeni paneller kurulduktan sonra menüyü tazele
bash agfo-ssh-menu/install.sh
```

Her aracın kendi klasöründeki `README.md` dosyası tüm ortam değişkenlerini,
güvenlik notlarını ve sorun giderme adımlarını içerir.

## Menüden şifresiz giriş

Her panel kurulumda, şifresinden bağımsız bir giriş jetonu üretir. Menü paketi
linkleri bu jetonla yazar; tıklayınca şifre sorulmaz, jeton doğrulanır
doğrulanmaz tarayıcı temiz adrese yönlendirilir. Jetonu görebilen kişi
CyberPanel yöneticisidir ve zaten sunucuya hâkimdir; yine de panelleri
`allow_ips` ile sabit IP'nize kilitlemek en iyisidir. Kapatmak için ilgili
panelin `config.json` dosyasında `auth.token_login: false`.

## Güvenlik notu

`agfo-ssh-terminal`, `agfo-firewall-ai`, `agfo-app-store` ve `agfo-file-manager` sunucuda **root yetkisiyle**
çalışır ve panellerine giren kişi sunucuya hâkim olur. Hepsinde:

* PBKDF2-SHA256 ile saklanan panel şifresi, IP başına kaba kuvvet kilidi
* HttpOnly + SameSite çerez, CSRF başlığı, Origin denetimi, varsayılan HTTPS
* `allow_ips` ile IP kısıtlaması (sabit IP'nizle kullanmanız önerilir)

Kurulumda `AGFO_*_DOMAIN` verirseniz CyberPanel'in mevcut Let's Encrypt
sertifikası bulunur ve tarayıcı uyarısı çıkmaz; sertifika yenilendiğinde
servisi tazeleyen günlük bir denetim de kurulur.

## Sürüm takibi

Sürüm numaraları her aracın `VERSION` dosyasında ve `install.sh` başındaki
`APP_VERSION` değişkenindedir. Sunucuda kurulu sürümü görmek için:

```bash
cat /opt/agfo-ssh-terminal/VERSION
cat /opt/agfo-firewall-ai/VERSION
cat /opt/agfo-app-store/VERSION
```

Yükseltmek için ilgili klasörü indirip `install.sh`'i yeniden çalıştırmak
yeterlidir.

### Runner'a yüklenecek ZIP'ler

```bash
bash tools/make-packages.sh    # dist/agfo-<arac>-<surum>.zip üretir
```

Her ZIP'in kökünde `install.sh` bulunur, yani doğrudan Package Runner'a
yüklenebilir.

Bir sürüm etiketi gönderildiğinde bu paketler GitHub Releases'e otomatik
eklenir:

```bash
git tag v2026.10.28 && git push origin v2026.10.28
```

Böylece sunucuya kurulan sürümü Releases sayfasındakiyle karşılaştırarak
güncelliği takip edebilirsiniz.

## Domain Manager paketi

[agfo-domain-manager 0.6.0](packages/agfo-domain-manager/agfo-domain-manager-0.6.0.zip) tam kurulum/yükseltme paketidir. SHA-256 ve önceki sürüm [packages/index.json](packages/index.json) içinde tutulur. `tools/make-packages.sh`, bu sürüm için arşivlenmiş paketi kaynak manifestine karşı doğrular ve Release çıktısına aynı baytlarla kopyalar. Ayrıntılar ve doğrulama sınırları [araç README](agfo-domain-manager/README.md) içindedir.
