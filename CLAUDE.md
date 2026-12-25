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
- Seri etiketi kaynağın kendi "Part/Bölüm/#N" etiketlerinden gelmez; bunlar silinir.
  Açıklamada kaynak, yazar, lisans ve yapılan değişiklik belirtilir (CC BY atıf şartı).
- Kullanıcı onayı olmadan yayın yapılmaz. Zamanlanmış işler yalnızca bulur, düzenler, onaya sunar.

## Kalite ve izleyici tutma (Süleyman, 13.12.2026, değiştirme)
- Süleyman'ın açık onayı olmadan hiçbir video YouTube'a ya da Instagram'a yüklenmez; gizli test yüklemesi de yok.
  Onaydan sonra YouTube Shorts ve Instagram Reels'te paylaşılır (13.12.2026: kontrollü yayına başla).
- İlk 2 saniye kaydırmayı durdurmalı: beklenmedik olay, son saniye kurtarış, zor çatışma, şaşırtıcı hamle,
  komik hata, gerçek tehlike, çoklu kill, refleks ya da merak anı. Yürüme, bekleme, menü ve sıradan
  görüntüyle açılmaz. Başlangıç zayıfsa kaynaktaki gerçek güçlü an bulunur ve kurgu ona göre kurulur.
  Hook için olay uydurulmaz.
- Sabit 30 saniye yok: HOOK → SETUP → TENSION → CLIMAX → PAYOFF. Deneme aralıkları 7-15, 15-25, 25-40,
  40-60 sn (kesin kural değil). 12 saniyelik olay 30 saniyeye uzatılmaz.
- Hareket, ses ve sahne değişimi yalnızca aday pencere üretir; anlamı zaman damgalı karelerle görsel
  inceleme belirler (`shorts/editorial.py`). Görüntünün desteklemediği olay kabul edilmez; güven düşükse
  kaydedilir. Ücretli yapay zekâ yok.
- Kurgu: bekleme ve tekrarlar kesilir, kritik hamle ve sonucu kalır, HUD ve oyun alanı korunur, ses dengelenir.
  Seslendirme, Türkçe anlatım ve altyazı yok; uygun oyun sesi kalabilir. Gereksiz efekt yok.
- "Part 1" etiketi iki durumda kullanılır (13.12.2026): (a) gerçek Part 2 hazırsa (beş koşul: merak hikâyesi,
  devam görüntüsü, Part 2 kurgulanmış ve hazır, Part 1 gerilimle bitiyor, Part 2 beklenen devamı gösteriyor;
  ikisi birlikte sunulur ve açıklamada "Devamı Part 2'de" yazar), ya da (b) kaynağın devamı hiç yoksa ve video
  yarıda kalıyorsa; bu durumda "Devamı Part 2'de" yazılmaz. Başka durumda Part etiketi yok.
- Açıklamaya "Kaynak video / Lisans / Değişiklik" bloğu eklenmez (Süleyman, 13.12.2026). CC0'da hiç kaynak
  satırı yok; CC BY ve CC BY-SA'da lisans şartı olduğu için tek kısa "Görüntü:" satırı kalır. Yayıncı notu
  (Supercell/Epic) kalır.
- Her videoya üç başlık: A) SEO, B) merak, C) topluluk. Yalnızca görüntüde doğrulanan olaya dayanır
  ("1v5" gibi iddialar kanıt yoksa düşer). Açıklama oyun, karakter ve olay sözcükleri içerir; etiket doldurma yok.
- 100 puanlık editoryal skor: hook 25, ilgi 25, tempo ve temizlik 20, kritik an ve sonuç 15, görüntü/ses 10,
  başlık uyumu 5. 80-100 doğrudan onaya, 65-79 mümkünse başka pencereyle revize edilip onaya, 65 altı yayınlanmaz
  ve yeni kaynak aranır (13.12.2026'da 85 zorunluluğu kaldırıldı). Viral tahmini değildir;
  her puanın zaman damgalı gerekçesi olur; gerekçesiz puan sayılmaz. Lisans, teknik kalite ve yanıltmayan
  metadata ayrı geçti/kaldı kapılarıdır. Son karar Süleyman'ın onayıdır.
- Yayın hedefi: günde en az 5 video (Süleyman, 13.12.2026 19:47; önce 1'di); ilk 10-15 yayın deneme dönemi. Eşiği geçmeyen video sayı
  için üretilmez; uygun video yoksa yeni kaynak aranır; aynı klip küçük efekt değişiklikleriyle tekrar yayımlanmaz.
  Kullanım hakkı belirsiz video onay panelinde açıkça "yayına uygun değil" diye gösterilir.
- Yayın akışı: onaylanan her video için approved/<tarih>-<ad>.json bildirimi (sha256, metadata, onay sözü) yazılır,
  sample.yml `onayli-yayin` moduyla yüklenir ve approved/published.json'a eklenir. Günlük zamanlama Claude Duet
  rutininden gelir (her gün 11:13 İstanbul): önce `olcum`, sonra `tarama`. Depoya cron eklenmez.
- Uzun bir kaynaktan çakışmayan en fazla 3 ayrı an çıkabilir (aynı klip tekrar değil); yayınlanan aralıklar
  approved/*.json `source` alanından okunup atlanır. samples dalı son 3 günün videolarını saklar.
- Yayın sonrası öğrenme: 24 sa, 72 sa ve 7 gün sonra erken bırakma, ortalama izlenme süresi, izlenme yüzdesi,
  tekrar izleme, paylaşım, abone kazanımı (`shorts/performance.py`). API'nin vermediği ölçüm uydurulmaz;
  bir seferde az değişken değiştirilir.

## Oyun seçimi ve süre (Süleyman, 25.12.2026 18:41 UTC, değiştirme)
- Halo istenmiyor: kanaldan çıkarıldı; havuzdaki Halo kaynakları kullanılmaz (engine yalnız kanaldaki oyunları işler).
- İstenen oyunlar: PUBG, Mobile Legends, Metin2, Knight Online, Brawl Stars ve benzeri popüler oyunlar.
  Yayıncı izni yalnız Brawl Stars'ta açık (Supercell); PUBG (Krafton), MLBB (Moonton), Metin2 (Gameforge),
  Knight Online (NTTGame) için izin bulunamadı ya da koşullar ticari kullanımı yasaklıyor: beklet.
- Oyun klipleri mümkünse 20 sn ve üstü: üretim akışı SHORTS_MIN_LEN=20 ile koşar; daha kısa olay uzatılmaz, reddedilir.

## Üretim modeli: tek kaynak → çok olay → toplu onay (Süleyman, 13.12.2026 18:31 UTC, değiştirme)

- Her Shorts için ayrı internet taraması yapılmaz. Önce kaynak havuzundaki (`shorts/pool.py`, Actions'ta
  `havuz` dalı + önbellek) kullanılmamış anlara bakılır; havuzda uygun olay kalmazsa yeni kaynak aranır.
- Bir kaynak bir kez indirilir; kaynak kimliği ve sha256 havuz dizininde saklanır. Aynı dosya başka kimlikle
  gelirse ikinci kopya tutulmaz.
- Videonun tamamındaki hareket tepeleri aday olaydır (`shorts/engine.py`). Daha önce kullanılan bir olayla
  çakışan kurgu render edilmeden atlanır: aynı mücadele farklı efektle ikinci video yapılmaz.
- 65-79 puan alan olay bir kez revize edilir (pencere genişletilip yeniden kesilir), iyi olan tutulur.
  Puan uğruna aynı sahneden benzer içerik üretilmez. Süre 7-60 sn, olaya göre; sabit değil.
- Uygun kaynak bulunur bulunmaz analiz ve render başlar; hedef (5-10) dolunca tarama durur; toplam süre sınırı var.
- Tarama, indirme, analiz ve render süreleri ayrı ölçülür ve onay listesine yazılır (`onay-listesi.md`).
- Onay bekleyen kliplerin aralıkları `approved/bekleyen.json` içinde; yayınlananlar `approved/*.json`.
- Actions dakikası harcamamak için depo değişkeni `SHORTS_RUNNER=self-hosted` ile kendi sunucusunda koşar.

## Procedural / Satisfying motoru (Süleyman, 13.12.2026 19:27 UTC, değiştirme)

- Ayrı modül: `shorts/procedural/` (Pymunk + Pillow/NumPy + FFmpeg, yalnız CPU). Oyun klipleri modülüne dokunmaz.
- Referans video yalnız tarz için incelendi; yeniden yayımlanmaz, birebir kopyalanmaz. Her video kendi kodumuzla, gerçek fizik simülasyonuyla üretilir; sonuç önceden belirlenmez.
- Dört format: multiply (Ball Multiplication), race (Marble Race), fit (Perfect Fit), escape (Impossible Escape). Her formatın kural/arena/parkur çeşitleri `produce.VARIANTS` içinde; onlarca anlamlı çeşit hedeflenir.
- Görünüm: 1080x1920 (önizleme 540x960), 30 fps, siyah zemin, neon, basit sayaç. Seslendirme/altyazı yok; yalnız kısa İngilizce soru ve videoda gerçekten cevaplanan sonuç. Ses efektleri kodla üretilir, müzik yok.
- Her videonun sonunda "Follow for more" (Süleyman: "Her videonun sonuna").
- Kalite kontrolü: ilk 2 sn kanca, hareket, akıcılık, fizik hatası, kadrajdan çıkan top, sayaç = yeniden sayım, ilerleme, cevap, temiz son kare, süre 15-45 sn, benzerlik, seed ile tekrar (aynı seed aynı simülasyon hash'i). Geçemeyen onaya gitmez.
- Kayıt: `data/procedural/registry.json` (seed, spec, sim_hash, sha256, imza). Yakın kopya (imza mesafesi < 0.12) onaya gitmez.
- Önizleme düşük çözünürlükte; yalnız seçilen video `python -m shorts procedural --hd <id>` ile 1080x1920 yeniden üretilir ve simülasyon hash'i önizlemeyle aynı olmalı.
- Yayın her video için Süleyman'ın açık onayıyla; ölçümler `vars.category = "procedural"` ile oyun kliplerinden ayrı raporlanır.
- YouTube'un tekrarlayan/seri üretim içerik kuralı: aynı şablonu art arda basma, çeşit ve sonuç gerçekten farklı olsun, başlık videodaki olayı anlatsın.

## Geliştirme kuralları
- Çalışma dalı `claude/otonom-shorts-pipeline`; `main`'e doğrudan itme ve birleştirme yok.
- Anahtarlar yalnızca GitHub Secrets'ta; depoya gizli bilgi yazılmaz.
- Kod: `shorts/sources/` (sağlayıcı adaptörleri, `rights.py` lisans kararı), `shorts/found.py`
  (keşif → edinme → editoryal kurgu → metadata), `shorts/editorial.py` (hook, değişken süre, puan, başlıklar, Part kuralı),
  `shorts/reevaluate.py` (ilk dört video). Komutlar: `python -m shorts discover --edit`, `python -m shorts reevaluate`.
- Gerçek HTTP testleri GitHub Actions'ta çalışır (`.github/workflows/sample.yml`); sonuçlar
  `samples` dalında `discovery.json` ve varsa `*-found-*.mp4` olarak durur.
