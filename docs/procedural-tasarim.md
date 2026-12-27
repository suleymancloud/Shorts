# Procedural / Satisfying motoru: teknik tasarım

## Referanstan çıkarılanlar (IMG_56283.mp4, 66,5 sn, 720x1280)
- İlk 3 sn ekranın üstünde küçük bir soru ("Will they all meet at the same point?").
- Siyah zemin, mor çapraz duvarlar ve turkuaz kavisli kaplar, neon çizgi izleri.
- İzler üst üste binerek ızgara desenleri ve mor→yeşil dolgular oluşturuyor.
- "BALLS" sayacı Fibonacci düzeninde artıyor (1, 2, 3, 5, 8 … 377); sonda kararıyor.
- Ses dinlenemedi; kare incelemesiyle yetinildi.

Biz bu tarzın ilkelerini kullanıyoruz (kanca soru, sürekli büyüyen hareket, ışık izi, sayaç, gerçek sonuç). Sahne, kural ve sayılar bizim; referans yeniden kullanılmıyor.

## Mimari
- `canvas.py`: dünya koordinatı 1080x1920; ışık izi tamponu (her kare sönümlenir), parıltı (¼ ölçek bulanıklık), metin.
- `sims.py`: `Sim` tabanı (Pymunk uzayı, seed'li rastgele, 30 fps × 6 alt adım, hız sınırı, NaN yakalama, sonuç/geçersiz/hata ayrımı, üst bindirme ve "Follow for more").
- `audio.py`: çarpışma tıkları (pentatonik) ve bitiş akoru, 44,1 kHz, kodla üretilir.
- `produce.py`: çeşit örnekleyici, simülasyon + ffmpeg boru hattı, kalite kontrolü, kayıt, benzerlik, onay listesi, HD yeniden üretim.

## Formatlar
| Format | Soru | Gerçek sonuç |
|---|---|---|
| multiply | Can 1 ball become N? | Süre içinde hedefe ulaştı mı, kaçta durdu |
| race | Which ball wins? | Bitiş çizgisini ilk geçen renk |
| fit | Will all N shapes fit? | Ağız çizgisinin altında kalan şekil sayısı |
| escape | Will all balls escape? / Can it break all rings? | Kaçan top ya da kırılan halka sayısı |

N sayıları kaptan, hedeften veya seed'den gelir; sonuç simülasyonun ürettiğidir.

## Determinizm
Aynı spec + seed → aynı simülasyon hash'i (her karenin durum özeti SHA-256). Kalite kontrolü simülasyonu ikinci kez çalıştırıp karşılaştırır. Kayıtta seed, spec, sim_hash, kare hash'i, MP4 sha256 tutulur.

## Benzerlik
12 örnek karenin 16x16 ortalama hash imzası; kayıttaki her videoyla bit farkı oranı. Aynı çeşit anahtarı (format + kural + arena) için mesafe 0,6 ile çarpılır. 0,12 altı yakın kopya sayılır.
