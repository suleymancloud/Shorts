# Sources, rights and the verification log

## The four gates

A source is only `USABLE` when all four say yes. Each defaults to no.

1. **Discovery** - we found it. Carries no permission whatsoever.
2. **Uploader rights** - an open licence that allows commercial editing and
   redistribution, or recorded explicit permission from the person who made the
   recording, with an evidence URL.
3. **Publisher rights** - the game publisher's own policy on using their game's
   content. Tracked on the `games` row, independent of gate 2. An uploader
   cannot license away rights in a game they do not own.
4. **Acquisition** - a permitted way to obtain the actual file
   (`direct_file`, `api_export`, `creator_provided`).

Music is a separate flag again: `THIRD_PARTY` blocks usability on its own.

## What is accepted as a licence

| Code | Commercial edit | Redistribute | Attribution | Share-alike |
|---|---|---|---|---|
| CC0-1.0, PD, PD-US | yes | yes | no | no |
| CC-BY-2.0/3.0/4.0 | yes | yes | **yes** | no |
| CC-BY-SA-3.0/4.0 | yes | yes | **yes** | **yes** |

Rejected outright: anything `-NC-` or `-ND-`.

When an open licence already permits the use, no per-file permission is
requested. That is the point of an open licence.

## What is NOT accepted as permission

Recorded as non-evidence and shown in the panel, never as a licence:

- "no copyright", "copyright free", "no copyright intended"
- "free to use", "non copyrighted"
- "credit to owner", "credits to the owner", "dm for credit", "dm for removal"
- "all rights belong to ..."
- the absence of a watermark
- putting the creator's name in the description

A source whose only basis is one of these stays `SOURCE_REVIEW_REQUIRED`.

## Providers

| Provider | Host | Licence data | File access | Notes |
|---|---|---|---|---|
| Wikimedia Commons | `commons.wikimedia.org` | per-file, machine readable | `direct_file` | genuinely free; gate 3 still applies |
| archive.org | `archive.org` | per-item `licenseurl` | `direct_file` | byte stream comes from a per-item `ia*.us.archive.org` node, which must also be reachable |
| YouTube CC | `youtube.googleapis.com` | `videoLicense=creativeCommon` | **none, by design** | search surface only; `file_url` is always `None` and `acquisition_method` always `UNKNOWN` |

No paid search service is used anywhere.

## YouTube and Instagram as sources

Both are used, but only in the two ways their terms allow:

- **Format research** - a public reel is studied for its shape (length, shot
  count, hook, cut rhythm, title pattern). Measurements go in
  `format_references`, which has no file column, so nothing from the studied
  reel can enter a render.
- **Finding creators to ask** - the YouTube Data API's search is permitted, and
  a creator found there can be asked for permission
  (`gce/permissions.py`).

Downloading a third party's video from either platform to re-edit and re-publish
is not implemented and will not be: the platforms' terms forbid the download,
the recording belongs to whoever made it, and automated matching claims such
uploads. `gce/discovery/youtube_cc.py` therefore returns `file_url=None` and
`acquisition_method="UNKNOWN"` by construction.

## Publisher policy verification log

All three are **UNVERIFIED**. No footage of these games can pass gate 3 until
the policy has been read on the publisher's own live page and recorded with its
conditions. Seeded URLs below are pointers to check, not findings.

| Game | Publisher | Policy URL to check | State | Checked |
|---|---|---|---|---|
| Roblox | Roblox Corporation | `en.help.roblox.com/hc/en-us/articles/115004647846` | UNVERIFIED | never |
| Brawl Stars | Supercell | `supercell.com/en/fan-content-policy/` | UNVERIFIED | never |
| Mobile Legends | Moonton | `www.mobilelegends.com/en/termsservice` | UNVERIFIED | never |

**Not verified in this session.** The dev container's network policy refuses
these hosts, and a policy must be read from the publisher's live page, not from
memory. Reading them from a normal network is the first task of stage 2.

## Platform rules verification log

| What | Needed for | State |
|---|---|---|
| YouTube Data API quota and upload terms | stage 6 | **not verified** |
| YouTube title/description limits (100 / 5000 used in code) | stage 4 | **not verified against live docs** |
| Instagram Content Publishing requirements and account type | stage 6 | **not verified** |
| Instagram caption / hashtag limits (2200 / 30 used in code) | stage 4 | **not verified against live docs** |

The numbers in `gce/metadata.py` are the commonly documented ones and are used
as conservative ceilings. They are marked unverified on purpose and must be
checked against the platforms' own current documentation before a real publish.

## Scan runs

| When (UTC) | Providers | Requests | Candidates | Usable | Pending | Outcome |
|---|---|---|---|---|---|---|
| 2026-12-10T12:12Z | wikimedia, archiveorg, youtube_cc | 0 | 0 | 0 | 0 | **blocked** - `commons.wikimedia.org` and `archive.org` refused with HTTP 403 by the dev container's network policy; youtube_cc disabled (no free key configured) |

Zero candidates here means "could not connect", not "nothing exists". The
provider code distinguishes the two and reports the reason verbatim; the raw
report is `var/scan_report.json` (not committed).


---

# Kaynak keşfi: genişletilmiş sağlayıcılar ve 2026-12-11 ölçümü

## Dört bağımsız eksen

Bir kaynağın kullanılabilmesi dört ayrı sorunun ayrı ayrı cevaplanmasına
bağlı. Biri "evet" diye diğerleri varsayılmaz:

1. **Keşif** — videoyu bulabiliyor muyuz?
2. **Yükleyenin hakkı** — yükleyen kişi yeniden kullanıma izin veriyor mu
   (açık lisans, ya da bireysel izin)?
3. **Edinim** — dosyayı almanın izinli bir yolu var mı? Açık lisans tek
   başına indirme hakkı vermez; platformun şartları ayrı bir sorudur.
4. **Yayın kapsamı** — PUBLISHABLE mı, yoksa yalnızca yerel önizleme mi?

Bu yüzden `youtube_cc` sağlayıcısı CC-BY video bulur ama `file_url=None` ve
`acquisition_method=UNKNOWN` döndürür. CC-BY bulmak, YouTube'dan indirme
hakkı vermez. Bu bir eksiklik değil, bilinçli bir sınır.

## Kayıtlı sağlayıcılar

`gce/scan.py` içindeki `PROVIDERS` sözlüğü tek kayıt yeridir. Yeni kaynak
eklemek bir modül ve bir satır demektir.

| sağlayıcı | ne verir | edinim |
|---|---|---|
| `wikimedia` | Commons, makine okunur lisans | doğrudan dosya |
| `archiveorg` | Internet Archive, öğe başına lisans | doğrudan dosya |
| `peertube` | SepiaSearch, PeerTube lisans enum'u | doğrudan dosya |
| `youtube_cc` | YouTube CC filtresi | **yok** — yalnızca keşif |

PeerTube bu listeye özellikle eklendi: YouTube'un aksine dosyayı kendisi
sunar ve şartları indirmeye izin verir, yani CC-BY bir sonuç kimsenin
bireysel izni olmadan asset'e dönüşebilir. YouTube'un dolduramadığı boşluk
tam olarak budur.

## 2026-12-11 taraması: gerçek sonuçlar

Her sağlayıcı ayrı ayrı denendi. Bir engelin diğerlerini durdurmadığı
mimaride ölçüm şu:

```
wikimedia  : BLOCKED - commons.wikimedia.org 403 (oturumun ağ ayarları)
archiveorg : BLOCKED - archive.org 403 (oturumun ağ ayarları)
peertube   : BLOCKED - sepiasearch.org 403 (oturumun ağ ayarları)
youtube_cc : anahtar yok
```

Üç 403'ün kaynağı bu oturumun proxy'si, sağlayıcılar değil. Kod doğru,
erişim kapalı.

**Önemli olan bulgu:** `youtube.googleapis.com` **erişilebilir**. Sahte bir
anahtarla denendiğinde proxy değil, YouTube'un kendisi cevap verdi:

```
HTTP 400 from youtube.googleapis.com:
  "API key not valid. Please pass a valid API key."
```

Yani YouTube keşfi için tek eksik ücretsiz bir API anahtarı. Alınması:
Google Cloud Console → YouTube Data API v3 → Enable → Credentials → API key.
Kart istemez. Sonra `.env` içine:

```
YOUTUBE_API_KEY=...
ENABLE_YOUTUBE_CC_DISCOVERY=true
```

Ancak yukarıdaki dördüncü eksen hatırlansın: bu anahtar videoları **bulur**,
indirme hakkı vermez. İndirme izni ayrı kurulmalıdır.

## Kendi kayıtlarınız

Kendi oyun kaydınız alternatif bir kaynaktır, önkoşul değil.
`rights_basis=own_recording` olduğu için yükleyen hakkı sorusu doğmaz ve
doğrudan PUBLISHABLE olur. `gce import-file` ile alınır.


---

## Dailymotion ve RUTUBE (keşif adaptörleri, Aralık 2026)

İkisi de **yalnız keşif** sağlayıcısı. Anahtarsız arama uçları var, yani
ücretsiz; ama güvenebileceğimiz bir lisans sinyali vermiyorlar ve izinli bir
indirme yolu sunmuyorlar. Bu yüzden her aday `file_url=None` ve
`acquisition_method=UNKNOWN` ile gelir.

| | Dailymotion | RUTUBE |
|---|---|---|
| Uç nokta | `api.dailymotion.com/videos` | `rutube.ru/api/search/video/` |
| API anahtarı | gerekmez | gerekmez |
| Lisans alanı | yok | yok |
| İndirme yolu | yok | yok |
| `.env` | `ENABLE_DAILYMOTION_DISCOVERY` | `ENABLE_RUTUBE_DISCOVERY` |

### Üç aşama ayrı tutulur

1. **Keşfetmek** — "böyle bir video var mı?" Dailymotion ve RUTUBE bunu
   yanıtlar.
2. **İndirmek** — "dosyayı almaya izinli miyim?" İkisi de **hayır**.
3. **Ticari yeniden kullanmak** — "kurguyu para kazanan bir kanalda
   yayınlayabilir miyim?" İkisi de bu konuda **sessiz**.

Bir aşamanın yanıtı diğerini söylemez. `gce eligibility` bu eksenleri ayrı
kolonlarda raporlar ve bilinmeyeni bilinmeyen olarak bırakır.

### Erişim engeli aşılmadı

Her iki sağlayıcı da yalnızca resmî, açık arama ucunu çağırır. Hiçbir
engel, parola veya DRM aşılmaya çalışılmadı; bu sağlayıcılar bir indirme
yolu sunmadığı için proje de bir indirme yolu uydurmuyor.

### Bu konteynerde ölçülen gerçek durum

`gce scan` (11 Aralık 2026, gerçek çalıştırma):

| Sağlayıcı | Sonuç |
|---|---|
| wikimedia | BLOCKED — `commons.wikimedia.org` proxy'de 403 |
| archiveorg | BLOCKED — `archive.org` proxy'de 403 |
| peertube | BLOCKED — `sepiasearch.org` proxy'de 403 |
| youtube_cc | BLOCKED — yapılandırmada kapalı (ücretsiz API anahtarı yok) |
| dailymotion | BLOCKED — `api.dailymotion.com` proxy'de 403 |
| rutube | BLOCKED — `rutube.ru` proxy'de 403 |

**Toplam: 0 aday.** Altı sağlayıcının her biri ayrı ayrı engellendi ve tarama
yine de sonuna kadar çalıştı — bir sağlayıcının 403'ü taramayı durdurmuyor.

Bu 403'ler **bu geliştirme konteynerinin** ağ ayarlarından geliyor, sitelerden
değil. Sizin bilgisayarınızda normal internet bağlantısıyla bu beş adres
büyük olasılıkla açılacaktır. Ölçmek için: `python -m gce.cli selftest`,
beşinci bölüme bakın.
