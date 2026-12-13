# GameClip Engine (Shorts deposu)

İnternette Roblox, Brawl Stars, Mobile Legends ve diğer popüler oyunların **yeniden kullanım hakkı
uygun** videolarını kendiliğinden bulan, en önemli anı seçip 9:16 Shorts/Reels'e çeviren ve
**yayından önce onaya sunan** sistem.

## Ürün gereksinimi (kalıcı)
1. İnternette oyun videolarını otomatik araştır.
2. PeerTube, Wikimedia Commons, Internet Archive, Vimeo, YouTube, Dailymotion, RUTUBE ve erişilebilir
   diğer kaynaklar için sağlayıcı adaptörleri; biri sonuç vermezse diğerleri denenir.
3. Yalnızca ticari düzenleme ve yeniden yayın izni olan videoları (CC0/kamu malı, CC BY, CC BY-SA)
   platformun izin verdiği yöntemle edin. İzin belirsizse beklet.
4. Videoyu analiz edip önemli oyun anını bul, 9:16'ya çevir.
5. Seslendirme, Türkçe anlatım ve altyazı ekleme; yalnızca uygun oyun sesini koru.
6. Kısa başlık, açıklama, hashtag yalnızca kaynağın kendi bilgisinden; olay uydurma. Kaynak ve lisans
   açıklamada belirtilir.
7. Hazır videoyu onaya sun.
8. Yalnızca onaylanan ve hakkı uygun videoları YouTube Shorts ve Instagram Reels'e gönder.
9. Performansı izleyip başarılı oyun ve edit biçimlerine öncelik ver.

Kesin şartlar ve geliştirme kuralları: [CLAUDE.md](CLAUDE.md). İş listesi: [TASKS.md](TASKS.md).

```
sağlayıcılar (shorts/sources/) → oyun ve lisans kontrolü (rights.py) → izinli dosyayı edin
→ hareket + ses analiziyle en güçlü an → 9:16 kesim (yalnızca oyun sesi) → kaynaklı başlık/açıklama
→ onay kuyruğu → (onaydan sonra) YouTube Shorts / Instagram Reels
```

```bash
python -m shorts discover --channel channels/bulunan.yaml            # sadece tara, raporla
python -m shorts discover --channel channels/bulunan.yaml --edit     # ilk uygun videoyu düzenle (yüklemez)
```

İsteğe bağlı ücretsiz anahtarlar (GitHub Secrets): `YOUTUBE_API_KEY` (YouTube keşfi), `VIMEO_TOKEN`
(Vimeo keşfi ve izinli indirme). Anahtar yoksa o sağlayıcı raporda "missing_credentials" görünür,
diğerleri çalışmaya devam eder.

---

## Eski mod: senaryo + seslendirmeli rehber (ana akış dışında)


Mobile Legends, Brawl Stars ve Roblox için Türkçe anlatımlı taktik ve ipucu Shorts'larını
her gün kendiliğinden üretip YouTube'a yükleyen hat. Oyun kaydı ya da ücretli servis gerekmez.

```
senaryo (content/rehber/ kuyruğu, bitince ücretsiz LLM) → Türkçe nöral seslendirme (edge-tts)
→ oyunun renklerinde sahne kartları (büyük anahtar kelime) → kelime kelime vurgulu altyazı
→ 1080x1920 MP4 → başlık, açıklama, hashtag, hayran içeriği notu → YouTube'a yükleme
```

Kanal profili: `channels/oyun-rehber.yaml`. Oyunlar sırayla döner (Brawl Stars → Mobile Legends → Roblox).

## Kalite kuralları (13.12.2026)
Yükleme kalite yükselene kadar kapalı. Her video: gerçek hook ile açılış, değişken süre (7-60 sn), boş anlar
kesilmiş, 100 puanlık editoryal skor (80+ onaya, 65-79 revize edilip onaya), üç başlık (SEO, merak, topluluk), Part 1/2 yalnızca
beş koşul sağlanırsa. Ayrıntı: `CLAUDE.md`, kod: `shorts/editorial.py`.

## İçerik kuralları
- Başkalarının videoları kullanılmaz; resmi logo ve oyun görseli kullanılmaz.
- Her açıklamaya oyuna göre "resmi değildir / onaylanmamıştır" notu eklenir. Brawl Stars için
  Supercell'in Hayran İçeriği Politikası'nın istediği Türkçe metin ve bağlantı kullanılır.
- LLM'e sayı, süre, yama numarası, "şu anki meta" iddiası ve karakter yeteneği ayrıntısı yazdırılmaz;
  hile, hesap satışı ve bedava elmas/Robux konuları yasaktır (`writer_rules`, `banned`).

## Nasıl çalışır

| Parça | Ne kullanılıyor | Ücret / anahtar |
|---|---|---|
| Senaryo | `content/rehber/` kuyruğu, bitince Gemini / NVIDIA NIM / Groq | Ücretsiz katman, anahtar sizde |
| Ses | Microsoft Edge nöral sesleri (`tr-TR-AhmetNeural`), yedek gTTS | Ücretsiz, anahtarsız |
| Görsel | Oyun renklerinde üretilen kartlar; isteğe bağlı Pexels stok video | Ücretsiz |
| Montaj | ffmpeg + libass | Ücretsiz |
| Yükleme | YouTube Data API v3 | Ücretsiz, OAuth |
| Zamanlama | GitHub Actions cron (günde 2 video: 09:00 ve 18:00) ya da VPS + Docker | Ücretsiz dakikalar yeterli |

Yüklenen her video `state/history.json` dosyasına yazılır; aynı senaryo iki kez yüklenmez.

## Kurulum (bir kez)

### 1) Senaryo için ücretsiz LLM anahtarı (en az biri)
- **Gemini:** https://aistudio.google.com/apikey → *Create API key* → `GEMINI_API_KEY`
- **NVIDIA NIM:** https://build.nvidia.com → profil → *API Keys* → `NVIDIA_API_KEY`

Kuyrukta 9 hazır senaryo var (günde 2 videoyla ilk 4-5 gün); sonrası LLM ile yazılır.

### 2) YouTube yükleme izni
1. https://console.cloud.google.com → yeni proje (örn. `shorts-bot`).
2. *APIs & Services → Library* → **YouTube Data API v3** → *Enable*.
3. *OAuth consent screen* → User type **External** → uygulama adı ve e-postanızı girin →
   *Scopes* adımında `.../auth/youtube.upload` ekleyin → *Test users* kısmına kanalın Google hesabını ekleyin.
4. Consent ekranında **Publish app → In production** deyin. (Testing modunda kalırsa izin 7 günde düşer.
   "Google bu uygulamayı doğrulamadı" uyarısı sadece size görünür; *Gelişmiş → devam et* diyebilirsiniz.)
5. *Credentials → Create credentials → OAuth client ID → Desktop app* → JSON'u indirin
   (`client_secret.json`, **repoya koymayın**).
6. Kendi bilgisayarınızda:
   ```bash
   pip install google-auth-oauthlib
   python scripts/youtube_auth.py client_secret.json
   ```
   Açılan tarayıcıda kanalın hesabıyla izin verin; ekrana 3 değer yazılır.

### 3) GitHub'a gizli anahtarları ekleyin
Repo → *Settings → Secrets and variables → Actions*:

| Secrets | Zorunlu mu |
|---|---|
| `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` | Yükleme için evet |
| `GEMINI_API_KEY` ve/veya `NVIDIA_API_KEY` (ya da `GROQ_API_KEY`) | Kuyruk bitince evet |
| `PEXELS_API_KEY` | Hayır (bazı sahnelere telefonla oyun oynayan insan videoları ekler) |

*Variables* sekmesi: `YT_PRIVACY` = `private` (varsayılan), `unlisted` ya da `public`.
İlk videoları `private` olarak kontrol edip sonra `public` yapmanız önerilir.

### 4) Çalıştırın
*Actions → "Shorts üret ve yükle" → Run workflow*. Sonrasında her gün 09:00 ve 18:00'de kendiliğinden çalışır.
Üretilen video her çalışmada *Artifacts* altından da indirilebilir.

## Yerelde deneme
```bash
sudo apt-get install ffmpeg          # Windows: winget install ffmpeg
pip install -r requirements-dev.txt
cp .env.example .env                 # anahtarları doldurun
python -m shorts check               # ayar ve kuyruk kontrolü
python -m shorts run --upload no     # sadece üret: output/<tarih>-<id>/video.mp4
python -m pytest -q
```

## İçerik ekleme
- **Hazır senaryo:** `content/rehber/010-....yaml`. Her dosyada `game` (mlbb / brawl / roblox) ve her
  sahnede ekranda büyük yazılacak `keyword` olur. Kuyruk dosya adı sırasıyla tüketilir.
- **LLM konuları:** `channels/oyun-rehber.yaml` içindeki `topics` listesi ("Oyun adı: konu").
- **Müzik:** `assets/music/` içine telifsiz mp3.

## Diğer profiller
- `channels/oyun.yaml` (klip modu): kendi oyun kayıtlarınızı `inbox/<oyun>/` klasörüne koyarsanız
  en hareketli 30 saniyeyi seçip dikey klip yapar. Yalnızca kendi kayıtlarınızla kullanın.
- `channels/escepte.yaml`: Eskişehir anlatımlı video örneği.

Workflow'u başka profille çalıştırmak için *Run workflow* ekranında `channel` alanını değiştirin.
VPS'te Docker ile çalıştırmak için: [deploy/vps.md](deploy/vps.md).

## Güvenlik
- Anahtarlar yalnızca GitHub Secrets ya da sunucudaki `.env` içinde durur; `.gitignore` `.env`,
  `client_secret*.json` ve `inbox/` içindeki kayıtları dışarıda tutar.
- Yüklemeler varsayılan olarak `private`; herkese açık yayına geçmek `YT_PRIVACY` değişkeniyle sizin kararınız.
