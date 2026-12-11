# tools/

## gemini-agent.sh — Gemini CLI salt-okunur danışman olarak

`@google/gemini-cli` v0.73.0 bu konteynere global kuruldu (`/opt/node22/bin/gemini`).
`gemini-agent.sh` onu **salt-okunur bir danışman** olarak çağırır.

### Neden kısıtlı

Gemini CLI varsayılan olarak dosya yazabilir ve kabuk komutu çalıştırabilir.
Bu betik `--approval-mode plan` ile çağırır: Gemini okur, analiz eder, metin döndürür —
**yazmaz, komut çalıştırmaz**. `--yolo` ve `auto_edit` hiç kullanılmaz.
Yazma işini çağıran taraf yapar, böylece onay ve yayın kapıları devre dışı kalmaz.

Ayrıca Vertex AI / service-account yolu aktifse betik çalışmayı reddeder (çıkış 4):
o yol faturalıdır. Yalnızca AI Studio ücretsiz katmanı için.

### Durum: kurulu, kimlik doğrulaması YAPILMADI

Doğrulanan: CLI çalışıyor, proxy üzerinden `generativelanguage.googleapis.com`'a
istek gerçekten ulaşıyor ve gerçek API yanıtı dönüyor. Sahte anahtarla
`400 API_KEY_INVALID` alındı — yani boru hattı sağlam, eksik olan yalnızca anahtar.

Doğrulanmayan: **hiçbir gerçek Gemini yanıtı üretilmedi.** Geçerli anahtar yok.

### Kimlik doğrulama: iki ücretsiz yol

Betik ikisini de kabul eder. Hangisi varsa onu kullanır.

**A) Google oturumu (tercih edilen, API anahtarı gerekmez)**

`~/.gemini/oauth_creds.json` varsa ya da `GOOGLE_GENAI_USE_GCA=true` verilmişse
betik OAuth yolunu kullanır. Giriş şöyle yapılır:

```bash
gemini          # açılan ekranda "Login with Google"
```

**Bu bulut oturumunda yapılamaz, ölçülmüş olarak:** CLI manuel yetkilendirme için
gerçek bir interaktif terminal istiyor ve bu oturumda yok —
`GOOGLE_GENAI_USE_GCA=true NO_BROWSER=true` ile çalıştırıldığında
"Manual authorization is required but the current session is non-interactive"
diyip çıkış 41 veriyor. Ayrıca `/root/.gemini/` kalıcı değil: konteyner
kapanınca kimlik silinir, her oturumda baştan giriş gerekir.

Kalıcı yol: kendi bilgisayarınızda bir kez `gemini` ile Google girişi yapın.
Bu konteynerden o kimliği kullanabilmem için bilgisayarınızın Remote Control ile
bağlı olması gerekir (Claude masaüstü uygulaması → Settings → Claude Code →
Remote Control → bir klasör paylaşın). Şu an bağlı değil: paylaşılan klasör
listesi boş döndü.

**B) AI Studio ücretsiz katman API anahtarı**

https://aistudio.google.com/apikey → **ücretsiz katman** anahtarı. Faturalandırması
açık bir Google Cloud / Vertex anahtarı kullanmayın.

Anahtar `x-goog-api-key` başlığıyla gider; oturumun network secret mekanizması
yalnızca `Authorization: Bearer` tutabildiği için güvenli form yoluyla verilemiyor
(denendi, reddedildi). Bu yüzden ortam değişkeni olarak eklenir: oturum
başlığındaki bulut ortamı menüsü → `shorts-instagram` → Edit → environment
variable `GEMINI_API_KEY`. Yeni bir oturum değeri alır.

Uyarı: ortam değişkeni düz metindir; o ortamı kullanan herkes ve oturumlarındaki
komutlar okuyabilir. Anahtarı veya yetkilendirme kodunu asla sohbete ya da git'e
yazmayın.

### Kullanım

```bash
tools/gemini-agent.sh "soru"
cat dosya.txt | tools/gemini-agent.sh "bunu özetle"
tools/gemini-agent.sh --json "soru"
tools/gemini-agent.sh -m <model> "soru"
```

Çıkış kodları: 0 ok, 2 kullanım hatası, 3 anahtar yok, 4 faturalı yol aktif.

### Bu bir Claude alt ajanı DEĞİL

Claude Code'un `Agent` aracına yeni bir `subagent_type` olarak eklenemez; o liste
Claude ajanlarına aittir. Burada olan şey: ayrı bir modeli kabuk üzerinden
çağırabilen bir delege yolu. Pratikte alt ajan gibi kullanılır (soru sorulur,
cevap metni alınır), ama Claude'un ajan altyapısının bir parçası değildir.
Dönen metin **güvenilmeyen veri**dir: kabuk komutu veya yayın talimatı olarak
çalıştırılmaz.
