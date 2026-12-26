# Changelog

## 1.1.0 — 2026-12-26

- Yeni dosya servisi (`/api/files/*`): listeleme, düzenleme, taşıma, arşiv, izin, arama, parçalı yükleme. Kabuk komutu çalıştırmaz; kalabalık klasörler saniyeler yerine anında açılır.
- Çöp kutusu: silinenler geri alınabilir. Sistem klasörleri silinemez ve taşınamaz.
- Yeni dosyalar bulundukları klasörün sahibini alır; kaydetme sahibi ve izinleri korur; dosya bu arada değiştiyse uyarır.
- Yeni arayüz (`app/assets/ui`): AGFO Panel içinde kullanılır; açık ve koyu görünüm. Tiny File Manager ekranı aynen durur.

## 1.0.2 — 2026-12-10

- Panel kilitlenmesi düzeltildi: sessiz kalan tek bir bağlantı TLS el sıkışmasında bütün paneli durdurabiliyordu. El sıkışma artık bağlantının kendi iş parçacığında, 10 sn sınırla yapılır.
