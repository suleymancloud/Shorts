# youtube-agent-skill — kurulum kaydı / provenance

## Ne istendi, ne kuruldu

İstenen: `komutakademi/yputube-agent-skill`.
Bu depo GitHub'da **yok**: `komutakademi` diye bir kullanıcı/organizasyon bulunamadı
(`user:komutakademi` araması Validation Failed, düz `komutakademi` araması boş),
`git ls-remote` hem `yputube-agent-skill` hem `youtube-agent-skill` yazımında
kimlik doğrulama istedi (yani herkese açık değil).

Kurulan: **`Jakeschincariol/youtube-agent-skill`** — bulunabilen en yakın herkese açık eşleşme.
Bu **farklı bir sahibin** deposudur, istenen depo değil.

- commit: `a2feb2104981a375ffd4f87ee04f4f5344ac43c6` (2026-09-16)
- lisans: MIT (kopya: `LICENSE-youtube-agent-skill`)
- boyut: 180K, harici bağımlılık yok

## Doğrulanan

- Paketteki 6 Python aracı yalnızca stdlib kullanıyor (`json, os, re, sys, csv, statistics`).
  `subprocess`, `os.system`, `eval`, `exec`, socket/urllib/requests **yok**; ağ çağrısı yok.
- SKILL.md dosyalarında curl/wget/pip/npm, token, cookie, OAuth, `.env` okuma yok.
- 11 skill'in hepsi "Nothing here publishes. This skill writes and you publish." diyor.
- API anahtarı veya hesap bağlantısı gerektirmiyor; ek harcama yok.

## Doğrulanmayan (dürüst kayıt)

- **6 Python aracı çalıştırılarak test EDİLMEDİ.** Oturumun otomatik izin denetimi,
  indirilen üçüncü taraf kodunu çalıştırmayı reddetti. Kod okundu, çalıştığı ölçülmedi.
- `hookscore.py` yazarının kendi ifadesiyle bir sezgisel (heuristic), tahmin aracı değil;
  74 gerçek hook üzerinde kalibre edilmiş. Yüksek puan başarı garantisi değildir.

## GameClip Engine ile ilişkisi

Bu skill'ler **metin** üretir (başlık, açıklama, bölüm, kurgu listesi, Shorts seçimi önerisi).
GameClip Engine'in onay ve yayın kapıları bundan etkilenmez: yayın hâlâ yalnızca
`gce/publish.py` kapılarından ve panel onayından geçer. Bir skill'in çıktısı
yayın talimatı değil, güvenilmeyen metin olarak ele alınır.

## SKILL.md sha256

a4d6583d9d8ef274bb589abd3c222330bcd5d731b1a05d921dd0d25b8b1ecb98  .agents/skills/yt-audit/SKILL.md
06d2fc094d59ec6da73d812bd7b21590f8099352922ea2e3151b45922bf315b3  .agents/skills/yt-chapters/SKILL.md
5b569ef7564d9ca271fd158f0cdbd835073eacc887139c7d6d15899142d46892  .agents/skills/yt-comment/SKILL.md
b9f83e8b972e91a4abb5e0f4f9fc4b5cde9e8727609ce1213b0e583718cd8aeb  .agents/skills/yt-edit/SKILL.md
0347a791664ff5d05eda87b2535e34ef8177c9e9b5e5c077c2f8113942108506  .agents/skills/yt-package/SKILL.md
c82983c91e69b1d816a978157dd1b3c37241611ad2a22463ad2c9291ca1b94cd  .agents/skills/yt-plan/SKILL.md
2777dd1f8f9ea04174bf13c9dc0132be907fb3852380376db359bcf786ba4f8e  .agents/skills/yt-retention/SKILL.md
23fe2c4c52b4dbdae03295d71a8bdede254a94b3d6b0da83b025e8b622020366  .agents/skills/yt-script/SKILL.md
7ce49d03104f4f94698ba57a3ef7aa826b697cd01cbc95d7d18dca912287c046  .agents/skills/yt-seo/SKILL.md
cbaaaf907bb14491baba0ea23e3415f268f7fff21897c6eb487e7cb1113b32c8  .agents/skills/yt-shorts/SKILL.md
2dae2b23919464450e66dde15eaa0fd6d82dac4ca5c6c553d8bf2d604d38bdb4  .agents/skills/yt-viral/SKILL.md
