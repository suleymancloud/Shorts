# GameClip Engine

Finds lawfully usable gameplay footage, cuts a short vertical edit from it,
writes a short title/caption from **verified** fields only, shows the whole
package to the owner for approval, and publishes **only** what the owner
approved.

Zero added budget. No paid API, no paid subscription, no new server, no paid
render or publishing service. If a free quota runs out, the system waits.

## Current state (2026-12-10)

| Stage | State |
|---|---|
| 1. Environment, git, structure, docs | **done** |
| 2. Real internet source discovery | **code done, scan blocked** - the dev container's network policy refuses `commons.wikimedia.org` and `archive.org`; see `docs/SOURCES.md` |
| 2b. Creator permission workflow | **done and tested** - the working route to footage of these three games |
| 3. File acquisition, analysis, edit | **done and run for real** - see `docs/RUNBOOK_PIPELINE.md` |
| 4. Title/caption generation + approval panel | **done and tested** (68 tests) |
| 5. Drive link and archive layout | **interface done, Drive not implemented** - the local backend is real; `DriveBackend` raises instead of pretending to sync |
| 6. YouTube / Instagram publishing | **queue + gate chain done and verified in DRY_RUN; no client exists** - the real adapters raise `NotImplementedAdapter` |
| 7. Scheduling, error handling, metrics | **partly** - the queue worker, window checks, reconciliation, idempotency, stop switch and ceilings all run; no OS scheduler wiring yet, no metrics |

Nothing in this repo has ever contacted YouTube or Instagram.

## Run it

```bash
python3 -m pip install -r requirements.txt
cp .env.example .env
python3 -m gce.cli doctor                      # environment, ceilings, paid-key check

# get a file in (three ways, all real)
python3 -m gce.cli import-file clip.mp4 --basis own_recording --publisher-state PERMITS
python3 -m gce.cli fetch-url  "https://..."  --basis open_licence --licence-commercial
python3 -m gce.cli make-test-video             # a labelled technical test clip

# candidates -> render -> draft
python3 -m gce.cli pipeline 1 --game "Mobile Legends" --character "Miya"
python3 -m gce.cli candidates 1                # the signals behind the choice
python3 -m gce.cli drafts

# review and decide
python3 -m gce.cli panel-set-password
python3 -m gce.cli panel                       # http://127.0.0.1:8765

# publish queue (DRY_RUN honoured)
python3 -m gce.cli queue
python3 -m gce.cli intents

# discovery, stop switch, permissions
python3 -m gce.cli scan --out var/scan.json
python3 -m gce.cli stop "reason" ; python3 -m gce.cli resume
python3 -m gce.cli perm-new "Creator" --game mobile-legends --owner "You"
python3 -m pytest -q
```

The full command-by-command walkthrough is `docs/RUNBOOK_PIPELINE.md`.

## Where footage comes from

For Roblox, Brawl Stars and Mobile Legends, openly licensed footage barely
exists, and an uploader's licence would not cover the game publisher's rights
anyway. Three routes work, and all three are free:

1. **Format research.** Study a reel on YouTube or Instagram for its *format*
   only - length, shot count, hook, cut rhythm, title pattern - and build an
   original edit in that shape. `format_references` stores measurements and has
   no file column at all, so nothing from a studied reel can reach a render.
2. **Creator permission.** Find the person who recorded the footage, ask, record
   the reply with its exact scope and evidence, and take the file from them
   (`gce/permissions.py`). A sent request grants nothing; silence is not consent;
   a grant missing any of edit / republish / monetise is not enough.
3. **Own recordings plus the publisher's fan-content policy.** No uploader-rights
   problem arises at all, leaving only the publisher gate.

What this repo will not do is download other people's YouTube or Instagram
videos to re-publish them. Both platforms' terms forbid the download, the
recording is someone else's copyright, and in practice such uploads get claimed
and demonetised - which defeats the point.

## The rules this code enforces

- **Human approval is structural, not a setting.** An approval is a SHA-256
  signature over the exact video bytes, audio, both platforms' texts, the
  hashtags, the target accounts and the publish window. Change any of them and
  the approval stops covering the package (`gce/approval.py`).
- **Only an authenticated owner panel session can approve.** Not a score, not a
  scheduler, not a file name, not a folder.
- **One publish intent per (approval, platform, account)**, enforced by a
  database constraint. Restarts, retries and re-renders cannot produce a second
  post.
- **A title never claims what the footage does not show.** Unverified event →
  `Gameplay`. A stitched montage cannot be a Penta Kill. Five kills are not a
  1v5. "World record" is refused outright (`gce/metadata.py`).
- **Discovery, rights and acquisition are three separate questions.** Finding a
  file is not permission to use it; permission to use it is not permission to
  download it; and the uploader's licence never covers the game publisher's own
  rights (`gce/rights.py`).
- **"No copyright" is not a licence.** Neither is a missing watermark or a credit
  line. Such phrases are recorded as non-evidence.

## Documents

`docs/PLAN.md` · `docs/SETUP.md` · `docs/RUNBOOK.md` · `docs/SOURCES.md` ·
`docs/ACCEPTANCE.md` · `TASKS.md` · `CLAUDE.md`


---

## Şu an gerçekten ne çalışıyor (2026-12-11, akşam)

Bu bölüm "yazıldı" ile "çalıştığı görüldü"yü ayırır.

### Çalıştığı canlı olarak görülen

- Yerel dosya → aday seçimi → 9:16 render → QA → önizleme → taslak
- Türkçe, mobil uyumlu onay paneli: giriş, pano, taslak sayfası, karar verme
- Onay paketini hash'e bağlama: metin değişirse onay düşer
- DRY_RUN kuyruğu: bütün kapılar gerçekten kontrol edilir, ağ sınırında durur
- Teknik test kapısı: DRY_RUN kapalıyken canlı yayın **reddedilir**
- Simülasyon/gerçek ayrımı: `yt-simulated-1` işaretlendi, niyet PENDING'e döndü
- Sağlayıcı başına tarama raporu: bir engel diğerlerini durdurmuyor
- `gce selftest`: altı bölümlük kurulum testi, gerçek bağlantı denemesiyle
- `gce eligibility`: hak ve para kazanma uygunluğunu **ayrı** raporlar
- Altı sağlayıcılı gerçek tarama: her biri ayrı ayrı engellendi, tarama
  yine de sonuna kadar çalıştı (0 aday — uydurma yok)

### Yazıldı, yerel sahte sunucuya karşı test edildi, canlı DENENMEDİ

- YouTube Data API v3 yükleme (devam ettirilebilir, parçalı, işlenme kontrolü)
- Instagram Graph API Reels konteyner akışı, **iki** yükleme yoluyla:
  `upload_type=resumable` (doğrudan dosya, herkese açık URL gerektirmez) ve
  `video_url` (Meta indirir). Doğrudan yol resmî dokümana karşı
  **doğrulanamadı**: `developers.facebook.com`, `graph.facebook.com` ve
  `rupload.facebook.com` bu ağda 403. Modülde UNVERIFIED olarak işaretli.
- Google Drive yedekleme (kota koruması dahil)
- OAuth token yenileme

Bunların hiçbiri gerçek bir hesaba bağlanmadı. Hiçbir video hiçbir platforma
yüklenmedi. Testler protokolün doğru konuşulduğunu kanıtlar, platformların
öyle davrandığını kanıtlamaz.

### Çalışmayan

- Açık lisanslı medya arşivleri bu oturumun ağında kapalı (403):
  Commons, Archive.org, SepiaSearch, Dailymotion, RUTUBE
- Bu yüzden **gerçek izinli bir oyun videosu henüz elde edilemedi**.
  Klip seçimi → 9:16 render → başlık zinciri çalışıyor ve ölçüldü, ama
  girdisi yok. Sentetik test videosu gerçek oyun klibi değildir
- Windows zamanlayıcı betiği yazıldı, bu konteynerde **çalıştırılamadı**
  (PowerShell ve Görev Zamanlayıcı burada yok)
- YouTube keşfi: ücretsiz API anahtarı eksik
- Hiçbir platform hesabı bağlı değil

Kurulum: [docs/WINDOWS.md](docs/WINDOWS.md) · Hesap bağlama:
[docs/OAUTH.md](docs/OAUTH.md) · Kaynaklar: [docs/SOURCES.md](docs/SOURCES.md)
