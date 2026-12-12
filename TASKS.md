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
- [x] Hareket + ses yüksekliğine göre en güçlü anı seç
- [x] 9:16 dikey kesim, yalnızca oyun sesi; seslendirme/altyazı/müzik yok
- [ ] Olay tespiti (çoklu kill, team wipe) için daha iyi sinyaller; birden fazla an
- [ ] Kaynak videoda filigran/kanal logosu varsa kırpma ya da beklet

## 4. Metadata
- [x] Başlık kaynak başlığın kendi sözcüklerinden, açıklamada kaynak/yazar/lisans/değişiklik
- [x] Dikkat çekici Türkçe başlık ve ilk satır: karelerde görünen karakter/mod/anlardan, kanıtsız iddia yok
- [x] "Part 1" / "Bölüm" / "#1" seri etiketleri başlıktan silinir
- [ ] Kaynak açıklama ve etiketlerinden karakter/mod çıkarma ("Mobile Legends Miya 1v5"), uydurmadan
- [x] Yarım biten anlar (`ends_mid_action`): Part 1 + aynı kaynaktan Part 2 (Süleyman, 12.12.2026)

## 5. Onay ve yayın
- [ ] Onay paneli: hazır videolar, kaynak ve lisans bilgisi, Onayla / Reddet (telefondan)
- [ ] Yalnızca onaylanan video YouTube Shorts'a (OAuth; `YT_REFRESH_TOKEN` eksik)
- [ ] Instagram Reels (Instagram Graph API; işletme hesabı ve izin Süleyman'ın adımı)
- [x] Zamanlanmış iş yalnızca bulur ve düzenler, yüklemez

## 6. Performans
- [ ] YouTube Analytics / Instagram Insights ile izlenme ve izleyici tutma takibi
- [ ] Başarılı oyun ve edit biçimlerine öncelik

## Eski modlar (ana akış dışında)
- Senaryo + Türkçe seslendirme modu (`channels/oyun-rehber.yaml`) ve kendi kaydından klip modu
  (`channels/oyun.yaml`) kodda duruyor ama zamanlanmış işte kullanılmıyor; ana akış `channels/bulunan.yaml`.
