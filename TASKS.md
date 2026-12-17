# TASKS.md — GameClip Engine iş listesi

Kapsam CLAUDE.md'deki kesin şartlarla sınırlıdır. Durum: [x] bitti, [~] sürüyor, [ ] sırada.

## 1. Kaynak keşfi (sağlayıcı adaptörleri)
- [x] Ortak arayüz: `search(query)` + `resolve(candidate)`, hata türleri (ağ, engel, eksik kimlik)
- [x] PeerTube (SepiaSearch dizini + videonun kendi sunucusu; lisans alanı, `downloadEnabled`)
- [x] Wikimedia Commons (dosya bazında lisans, doğrudan dosya)
- [x] Internet Archive (`licenseurl`, doğrudan dosya)
- [x] Vimeo (CC filtreleri; yalnızca sahibi indirmeyi açtıysa) — `VIMEO_TOKEN` gerekir
- [x] YouTube (yalnızca keşif, `videoLicense=creativeCommon`) — `YOUTUBE_API_KEY` gerekir
- [x] Dailymotion, RUTUBE (yalnızca keşif; lisans alanı yok, indirme izni yok → beklet)
- [~] Gerçek HTTP yanıtlarıyla test (GitHub Actions) ve sonuç raporu
- [ ] Daha fazla kaynak: Pixabay/Pexels video (ücretsiz anahtar), Openverse, diğer PeerTube dizinleri,
      Bilibili/Twitch/Kick (önce koşullarda indirme ve lisans durumu incelenecek)
- [ ] Sorgu genişletme: karakter/mod adları (Miya, Mortis, 1v5, team wipe), çok dilli sorgular

## 2. Hak doğrulama
- [x] Lisans sınıflandırma: uygun (CC0, CC BY, CC BY-SA) / ret (NC, ND) / beklet (belirsiz)
- [x] Platform indirme izni yoksa beklet
- [x] Görüntü doğrulaması: oyun içi görüntü mü, gerçek insan var mı (Gemini ücretsiz katman; anahtar yoksa beklet).
      İlk gerçek testte "Brawl_Stars_Simulator" adlı CC0 video bir sınıf sunumu çıktı; bu yüzden eklendi.
- [x] Yayıncı politikası kontrolü (12.12.2026): Supercell ve Epic izin veriyor; Roblox ve Moonton belirsiz;
      Minecraft başkasının yorumsuz kaydına izin vermiyor. Belirsizse yayın aşamasında beklet.
- [ ] Brawl Stars ve Fortnite için daha çok izinli kaynak bulmak (şu an PeerTube'da az)
- [ ] Bekleyen adayların listesi ve tekrar kontrol

## 3. Edinme ve düzenleme
- [x] Yalnızca uygun adayın platformun sunduğu dosyasını indir (boyut sınırı)
- [x] Hareket + ses yalnızca aday pencere; anlam zaman damgalı kare tablosuyla görsel incelemede (13.12)
- [x] Hook ile açılış, değişken süre (7-60 sn), boş anların kesimi, 60 sn sınırı (13.12)
- [x] Oyuna özel olay listeleri (Brawl, MLBB, Roblox); düşük güven bekletilir (13.12)
- [x] 9:16 dikey kesim, yalnızca oyun sesi; seslendirme/altyazı/müzik yok
- [x] Kaynak başına birden fazla aday pencere, en iyisi seçilir (13.12)
- [x] 100 puanlık editoryal skor, zaman damgalı gerekçe, ölçülen sinyallerle sınır; lisans/teknik/metadata kapıları (13.12)
- [x] Eşikler (13.12 güncel): 80+ onaya, 65-79 revize edip onaya, 65 altı yayınlanmaz; kapılar ayrı
- [x] Part 1: gerçek Part 2 hazırsa ya da kaynağın devamı hiç yoksa (o zaman "Devamı" yazılmaz)
- [ ] İlk gerçek yayın: Süleyman'ın onayıyla YouTube Shorts; Instagram Reels bağlantısı Süleyman'ın adımı
- [ ] Günde en az bir video (zamanlama ana sohbetten kurulacak)
- [x] İlk dört videonun yeniden değerlendirmesi: `python -m shorts reevaluate` (13.12)
- [ ] Kontrollü zoom (HUD'u kesmeden), hız ayarı
- [ ] Kaynak videoda filigran/kanal logosu varsa kırpma ya da beklet

## 4. Metadata
- [x] Başlık kaynak başlığın kendi sözcüklerinden, açıklamada kaynak/yazar/lisans/değişiklik
- [x] Dikkat çekici Türkçe başlık ve ilk satır: karelerde görünen karakter/mod/anlardan, kanıtsız iddia yok
- [x] "Part 1" / "Bölüm" / "#1" seri etiketleri başlıktan silinir
- [ ] Kaynak açıklama ve etiketlerinden karakter/mod çıkarma ("Mobile Legends Miya 1v5"), uydurmadan
- [x] Üç başlık: A) SEO, B) merak, C) topluluk; görüntüde doğrulanmayan iddia düşer (13.12)
- [x] Part 1/2 yalnızca beş koşulun hepsi sağlanırsa (Süleyman, 13.12.2026)

## 5. Onay ve yayın
- [ ] Onay paneli: hazır videolar, kaynak ve lisans bilgisi, Onayla / Reddet (telefondan)
- [ ] Yalnızca onaylanan video YouTube Shorts'a (anahtar çalışıyor; Süleyman kalite yükselene kadar yükleme istemiyor, 13.12)
- [ ] Instagram Reels (Instagram Graph API; işletme hesabı ve izin Süleyman'ın adımı)
- [x] Zamanlanmış iş yalnızca bulur ve düzenler, yüklemez

## 6. Performans
- [x] Ölçüm planı ve kod iskeleti: 24 sa / 72 sa / 7 gün, uydurma ölçüm yok (`shorts/performance.py`, 13.12)
- [ ] YouTube Analytics okuma izni (yt-analytics.readonly) için yeni yenileme anahtarı (Süleyman'ın adımı)
- [ ] Instagram Insights
- [ ] Başarılı oyun ve edit biçimlerine öncelik

## Eski modlar (ana akış dışında)
- Senaryo + Türkçe seslendirme modu (`channels/oyun-rehber.yaml`) ve kendi kaydından klip modu
  (`channels/oyun.yaml`) kodda duruyor ama zamanlanmış işte kullanılmıyor; ana akış `channels/bulunan.yaml`.
