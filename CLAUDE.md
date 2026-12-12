# CLAUDE.md — GameClip Engine (bu depo)

Bu dosya kalıcı ürün gereksinimidir. Her geliştirme bu kapsamı korur; kapsamı yalnızca
Süleyman'ın kendi açık talimatı değiştirir. Ayrıntılı gereksinim: README.md "Ürün gereksinimi",
iş listesi: TASKS.md.

## Ana hedef
Sistem, insan müdahalesi olmadan internette oyun videosu bulur, yeniden kullanım hakkını doğrular,
önemli anı otomatik seçip 9:16 Shorts/Reels'e çevirir ve Süleyman'ın onayına sunar. Yalnızca
onaylanan ve yayın hakkı uygun videolar YouTube Shorts ve Instagram Reels'e gönderilir.
Başarı ölçütü: sistemin kendi bulduğu uygun internet videosundan otomatik edit üretmesi.

## Kesin şartlar (değiştirme)
- Kullanıcıdan ekran kaydı, ham video ya da klasöre video yüklemesi istenmez. "Kendi kaydını ver"
  seçeneği ana akışın yerine konmaz.
- Seslendirme, TTS, altyazı, Türkçe anlatım üretilmez. Yalnızca uygun oyun sesi korunur.
- Ücretli API, yeni sunucu ya da abonelik alınmaz (ücretsiz katmanlar ve GitHub Actions serbest).
- Kaynak keşfi birkaç platformla sınırlanmaz; bir sağlayıcıda sonuç yoksa diğerleri denenir.
- Yalnızca ticari kullanım VE düzenleme izni olan videolar (CC0/kamu malı, CC BY, CC BY-SA),
  platformun izin verdiği yöntemle (resmi API / platformun sunduğu indirme dosyası) edinilir.
  NC ya da ND lisanslar reddedilir.
- Lisans uygun olsa da görüntü doğrulanmadan (gerçekten o oyunun oyun içi görüntüsü mü, gerçek insan
  görünüyor mu) onaya sunulmaz; gerçek insan görünen videolar reddedilir (`shorts/verify.py`).
- Yayıncı kuralı da kontrol edilir (`channels/bulunan.yaml` → `publisher_ok`): yalnızca oyun yayıncısının
  hayran videosuna ve reklam gelirine izin verdiği oyunlar "paylaşıma hazır" olur (12.12.2026: Brawl Stars,
  Fortnite evet; Roblox, Mobile Legends belirsiz; Minecraft yorumsuz başkası kaydına izin vermiyor).
- İzin belirsizse o kaynak bekletilir (`beklet`); geliştirme durmaz.
- Platform korumaları aşılmaz (CAPTCHA, giriş duvarı, indirme yasağı, istek sınırı). İndirme izni
  vermeyen platformlarda (YouTube, Dailymotion, RUTUBE) yalnızca keşif yapılır.
- Uygun video bulunamadığında bulunmuş gibi davranılmaz; engeller, eksik API kimlikleri ve denenen
  alternatifler raporlanır.
- Başlık, açıklama ve etiketler yalnızca kaynağın kendi bilgisinden ve videoda görünenlerden gelir; olay uydurulmaz.
- Başlık merak uyandırır (soru, şaşırtıcı kelime, bir emoji olabilir) ama yalnızca karelerde görünen gerçeklere dayanır;
  kanıtı olmayan sayı, "1v5", galibiyet iddiası kabul edilmez (Süleyman, 12.12.2026).
- Video sonucu göstermeden bitiyorsa (`ends_mid_action`) başlığa "Part 1" yazılır ve devamı aynı kaynaktan
  "Part 2" olarak hazırlanır; Part 2 de görüntü kontrolünden geçmezse seri yapılmaz (Süleyman, 12.12.2026).
  Kaynağın kendi "Part/Bölüm/#N" etiketleri silinir.
  Açıklamada kaynak, yazar, lisans ve yapılan değişiklik belirtilir (CC BY atıf şartı).
- Kullanıcı onayı olmadan yayın yapılmaz. Zamanlanmış işler yalnızca bulur, düzenler, onaya sunar.

## Geliştirme kuralları
- Çalışma dalı `claude/otonom-shorts-pipeline`; `main`'e doğrudan itme ve birleştirme yok.
- Anahtarlar yalnızca GitHub Secrets'ta; depoya gizli bilgi yazılmaz.
- Kod: `shorts/sources/` (sağlayıcı adaptörleri, `rights.py` lisans kararı), `shorts/found.py`
  (keşif → edinme → an seçimi → 9:16 kesim → metadata). Komut: `python -m shorts discover --edit`.
- Gerçek HTTP testleri GitHub Actions'ta çalışır (`.github/workflows/sample.yml`); sonuçlar
  `samples` dalında `discovery.json` ve varsa `*-found-*.mp4` olarak durur.
