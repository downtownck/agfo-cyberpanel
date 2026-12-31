# AGFO Belgeler (agfo-docs) — değişiklikler

## 1.2.1 — 2026-12-31
- Başlıklar: ekranda çizilmemiş uzak sayfalardaki başlıklara da gidilir (önce sayfaya, sonra başlığa).

## 1.2.0 — 2026-12-31
- Sol panelde **Başlıklar** sekmesi: açık belgenin Başlık 1–6'ları girintili liste; tıklayınca belge o başlığa gider, yazarken güncellenir. Belge açılınca bu sekme öne gelir.
- AI işlemi başlayınca seçilen alan belgede turuncu işaretle kalır; sonuç kutusunda "Değişecek" metni görünür, tıklayınca o yere gider.
- AI'nın değiştirdiği ya da eklediği yerler açık yeşil zemin ve ince alt çizgiyle işaretlenir. İşaretler yalnız ekranda durur, DOCX'e yazılmaz; alt çubuktaki "AI işaretlerini kaldır" ile silinir. Metin düzenlendikçe işaretler yerinde kalır.

## 1.1.0 — 2026-12-31
- AI artık AGFO Panel'in AI motorundan çalışır (`/ai/v1`, uygulama anahtarı `agfoap.…`). Kurulum, panel aynı sunucudaysa anahtarı panelden kendisi alır; istekler 127.0.0.1 üzerinden gider.
- AI panelinde model seçimi (panelin model listesi; seçilen model kaydedilir, varsayılan `openai|gpt-6.2-sol`).
- İçerik, Denetim, Çeviri ve Sohbet istemleri AI Editor şablonlarından alındı; sonuç HTML olarak gelir.
- AI Manager isteğe bağlı kaldı: Ses sekmesi yalnız AI Manager anahtarı varken görünür; panel anahtarı yoksa metin işleri de AI Manager'a gider.
- Kurulum ilk şifreyi çıktıda gösterir.
- Ayarlar: AGFO Panel adresi ve uygulama anahtarı.

## 1.0.0 — 2026-12-31
- İlk sürüm: SuperDoc 1.47.7 (AGPL-3.0) tabanlı web Word (.docx) editörü, Netcup, port 8834.
- Belgeler: yükle, yeni, kaydet (Ctrl+S, 90 sn otomatik kayıt), indir, yeniden adlandır, sil (çöp kutusu), sürüm geçmişi (son 30) ve geri yükleme.
- Kipler: Düzenleme, Öneri (değişiklik izleme), Görüntüleme.
- AI paneli (AI Manager `/editor/*` uçları): İçerik işlemleri, Denetim dili, Çeviri, Sohbet, Sesli oku. AI Manager anahtarı tarayıcıya gitmez; sunucu çağırır.
- Güvenlik: PBKDF2 şifre, CyberPanel menüsünden jetonla giriş, IP kilidi, CSRF başlığı, Origin denetimi, sıkı CSP.
