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

### Anahtar nasıl verilir

Gemini API anahtarı `x-goog-api-key` başlığıyla gider; oturumun network secret
mekanizması yalnızca `Authorization: Bearer` tutabildiği için anahtar o yoldan
verilemiyor. Anahtarı ortam değişkeni olarak eklemek gerekiyor:

1. https://aistudio.google.com/apikey — **ücretsiz katman** anahtarı alın.
   Faturalandırması açık bir Google Cloud / Vertex anahtarı kullanmayın.
2. Oturum başlığındaki bulut ortamı menüsü → `shorts-instagram` → Edit →
   environment variable olarak `GEMINI_API_KEY` ekleyin.
3. Yeni bir oturum bu değeri alır.

Uyarı: ortam değişkeni olarak saklanan değer düz metindir; o ortamı kullanan
herkes ve oturumlarındaki komutlar okuyabilir. Anahtarı sohbete veya git'e yazmayın.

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
