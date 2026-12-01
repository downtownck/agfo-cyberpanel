# AGFO Domains

Alan adı portföyü için [DomainMOD](https://github.com/domainmod/domainmod) (kayıt firması, hesap, bitiş tarihi, maliyet, SSL takibi) ve önünde AGFO paneli. Port 8830.

- DomainMOD kurulumda GitHub'dan indirilir, sha256 doğrulanır; verisi ayrı `domainmod` veritabanında.
- Günlük görevler (bitiş uyarıları) `agfo-domains-cron.timer` ile 06:17'de çalışır.

Kurulum: `bash install.sh` · Kaldırma: `bash /opt/agfo-domains/uninstall.sh` (`AGFO_DOM_PURGE=1` ile her şey).
