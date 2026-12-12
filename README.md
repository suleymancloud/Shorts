# Shorts — otonom YouTube Shorts fabrikası

Kendi oyun kayıtlarınızdan (Mobile Legends, Brawl Stars, Roblox) her gün kendiliğinden dikey
Shorts kesip YouTube'a yükleyen hat. Ücretli video servisi kullanmaz.

```
oyun kaydı (inbox/<oyun>/) → kaydı saniye saniye puanla (hareket + ses)
→ en hareketli 30 saniyeyi seç → 1080x1920 dikey format (yatay kayıtta bulanık arka plan)
→ kanca yazısı + oyun etiketi + "takip et" kutusu + ilerleme çubuğu
→ oyuna göre başlık, açıklama, hashtag → YouTube Data API ile yükleme
```

Kanal profili: `channels/oyun.yaml` (oyunlar, kanca yazıları, başlık kalıpları, klip uzunluğu).

## Oyun kaydı nasıl eklenir
- Kayıtlar `inbox/mlbb/`, `inbox/brawl/`, `inbox/roblox/` klasörlerine konur. Klasör yerine
  dosya adında oyun adı da geçebilir (`brawl_stars_mac3.mp4`).
- Telefon ekran kaydı (yatay ya da dikey), mp4/mov/mkv/webm olur. 1-15 dakikalık maç kayıtları idealdir.
- Uzun bir kayıttan birbirine binmeyen en fazla 3 klip çıkar (`max_clips_per_source`).
- Oyunlar sırayla döner: az önce Brawl Stars paylaşıldıysa sıradaki klip başka oyundan seçilir.
- Hangi kayıttan hangi saniyelerin paylaşıldığı `state/history.json` dosyasına yazılır; aynı an iki kez paylaşılmaz.
- Gelen kutusu boşsa zamanlanmış çalışma hata vermeden biter.
- **Sadece kendi kayıtlarınızı kullanın.** Başkasının videosunu yeniden yüklemek telif talebine,
  gelirden çıkarılmaya ve kanal uyarısına yol açar.

Kayıtların bulut üzerinden otomatik gelmesi (Google Drive klasörü) ayrıca bağlanacak.

## Nasıl çalışır

| Parça | Ne kullanılıyor | Ücret / anahtar |
|---|---|---|
| En iyi anı seçme | ffmpeg `scdet` (görüntü değişimi) + `ebur128` (ses yüksekliği) | Ücretsiz |
| Montaj | ffmpeg + libass, Inter yazı tipi | Ücretsiz |
| Yükleme | YouTube Data API v3 | Ücretsiz, OAuth |
| Zamanlama | GitHub Actions cron (günde 2 video: 09:00 ve 18:00) ya da VPS + Docker | Ücretsiz dakikalar yeterli |

## Kurulum (bir kez)

### 1) YouTube yükleme izni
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

### 2) GitHub'a gizli anahtarları ekleyin
Repo → *Settings → Secrets and variables → Actions*:

| Secrets | Zorunlu mu |
|---|---|
| `YT_CLIENT_ID`, `YT_CLIENT_SECRET`, `YT_REFRESH_TOKEN` | Yükleme için evet |
| `GEMINI_API_KEY`, `NVIDIA_API_KEY`, `PEXELS_API_KEY` | Yalnızca anlatımlı video modu için |

*Variables* sekmesi: `YT_PRIVACY` = `private` (varsayılan), `unlisted` ya da `public`.
İlk videoları `private` olarak kontrol edip sonra `public` yapmanız önerilir.

### 3) Çalıştırın
*Actions → "Shorts üret ve yükle" → Run workflow*. Sonrasında her gün 09:00 ve 18:00'de kendiliğinden çalışır.
Üretilen video her çalışmada *Artifacts* altından da indirilebilir.

## Yerelde deneme
```bash
sudo apt-get install ffmpeg          # Windows: winget install ffmpeg
pip install -r requirements-dev.txt
cp .env.example .env                 # YouTube anahtarlarını doldurun
# bir oyun kaydını inbox/mlbb/ içine koyun, sonra:
python -m shorts check --channel channels/oyun.yaml
python -m shorts run --channel channels/oyun.yaml --upload no   # output/<tarih>-<oyun>-.../video.mp4
python -m pytest -q
```

## Ayarlar (`channels/oyun.yaml`)
- `clip_seconds`: klip uzunluğu (varsayılan 30, en fazla 58).
- `fg_aspect`: yatay kaydın yanlardan ne kadar kırpılacağı (1.4 aksiyonu büyütür, 1.78 hiç kırpmaz).
- `games.<oyun>.hooks` / `titles`: üstteki kanca yazısı ve başlık kalıpları; `{label}` oyun adıyla değişir.
- `clip_music: true` + `assets/music/` içine telifsiz mp3 → oyun sesinin altına müzik.
- `cta_text`: son 3 saniyede çıkan kutu ("Takip et, her gün yeni klip").

## Anlatımlı video modu (ikinci profil)
`channels/escepte.yaml` profili senaryo + Türkçe seslendirme + fotoğraflarla anlatımlı Shorts üretir
(Eskişehir örneği). Kullanmak için workflow'da `--channel channels/escepte.yaml` verin;
senaryo kuyruğu `content/queue/`, LLM anahtarları `GEMINI_API_KEY` / `NVIDIA_API_KEY`.

VPS'te Docker ile çalıştırmak için: [deploy/vps.md](deploy/vps.md).

## Güvenlik
- Anahtarlar yalnızca GitHub Secrets ya da sunucudaki `.env` içinde durur; `.gitignore` `.env`,
  `client_secret*.json` ve `inbox/` içindeki kayıtları dışarıda tutar.
- Yüklemeler varsayılan olarak `private`; herkese açık yayına geçmek `YT_PRIVACY` değişkeniyle sizin kararınız.
