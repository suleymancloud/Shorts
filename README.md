# Shorts — otonom YouTube Shorts fabrikası

Ücretli video servisi kullanmadan, kendi kendine dikey (9:16) Shorts üretip YouTube'a yükleyen hat.

```
senaryo (kuyruk ya da ücretsiz LLM) → Türkçe nöral seslendirme (edge-tts)
→ sahne görselleri (Wikimedia / Pexels / uygulama ekran görüntüleri / renk geçişi)
→ kelime kelime vurgulu altyazı + kanca + çağrı kutusu → 1080x1920 MP4
→ başlık, açıklama, etiket, görsel atıfları → YouTube Data API ile yükleme
```

İlk kanal profili: **Eskişehir keşif kanalı** (`channels/escepte.yaml`) — her video
"EsCepte'yi indir" çağrısıyla biter. Yeni kanal için bu dosyayı kopyalamak yeterli.

## Nasıl çalışır

| Parça | Ne kullanılıyor | Ücret / anahtar |
|---|---|---|
| Senaryo | Önce `content/queue/` içindeki hazır senaryolar, bitince Gemini / NVIDIA NIM / Groq | Ücretsiz katman, anahtar sizde |
| Ses | Microsoft Edge nöral sesleri (`tr-TR-AhmetNeural`), yedek gTTS | Ücretsiz, anahtarsız |
| Görsel | Wikimedia Commons (lisans atfı otomatik), Pexels (isteğe bağlı), `assets/brand/` | Ücretsiz |
| Montaj | ffmpeg + libass | Ücretsiz |
| Yükleme | YouTube Data API v3 (günde ~100 yükleme hakkı) | Ücretsiz, OAuth |
| Zamanlama | GitHub Actions cron (günde 2 video: 09:00 ve 18:00) ya da VPS + Docker | Ücretsiz dakikalar yeterli |

Yüklenen her senaryo `state/history.json` dosyasına yazılır; aynı senaryo iki kez yüklenmez,
LLM eski başlıkları görüp tekrar etmez.

## Kurulum (bir kez)

### 1) Senaryo için LLM anahtarı (en az biri)
- **Gemini:** https://aistudio.google.com/apikey → *Create API key* → `GEMINI_API_KEY`
- **NVIDIA NIM:** https://build.nvidia.com → profil → *API Keys* → `NVIDIA_API_KEY`

Kuyrukta 8 hazır senaryo var; anahtar eklemeden ilk 4 gün de çalışır.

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
| `PEXELS_API_KEY` | Hayır (daha çok stok video için) |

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
- **Hazır senaryo:** `content/queue/009-....yaml` (örnekler klasörde). Kuyruk sırayla tüketilir.
- **Uygulama görselleri:** `assets/brand/escepte/` içine ekran görüntüleri → son sahnede kullanılır.
- **Müzik:** `assets/music/` içine telifsiz mp3.
- **Yeni kanal / proje:** `channels/escepte.yaml` dosyasını kopyalayın (konu, ses, çağrı, etiketler),
  `queue_dir` ve `brand_dir` alanlarını yeni klasörlere yöneltin, workflow'da `--channel` verin.

VPS'te Docker ile çalıştırmak için: [deploy/vps.md](deploy/vps.md).

## Güvenlik
- Anahtarlar yalnızca GitHub Secrets ya da sunucudaki `.env` içinde durur; `.gitignore` `.env` ve
  `client_secret*.json` dosyalarını dışarıda tutar.
- Senaryo kuralları LLM'e fiyat, adres, çalışma saati ve doğrulanmamış istatistik yazdırmaz.
- Wikimedia görsellerinin yazar ve lisans bilgisi açıklamaya otomatik eklenir.
