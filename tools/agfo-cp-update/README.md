# agfo-cp-update

CyberPanel'i, içine eklenen AGFO parçalarını (Package Runner, SafeGuard, WP Backup, AGFO TOOLS menüsü…) kaybetmeden günceller.

```bash
install -m 0755 agfo-cp-update /usr/local/sbin/agfo-cp-update
agfo-cp-update backup          # kopya + bugünkü durum
agfo-cp-update update --yes    # resmî yükseltme, ekleri geri kurma, denetim
agfo-cp-update check           # yedekteki durumla karşılaştır
agfo-cp-update rollback <ad> --yes
```

Ekler Django denetiminden geçmezse CyberPanel ekler olmadan, çalışır halde bırakılır. Kopyalar `/var/backups/agfo-cp` altında,
yalnız root'a açıktır (son 3). Kaldırma: betiği ve bu klasörü silin.
