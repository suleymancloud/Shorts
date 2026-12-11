# TASKS

## Done
- [x] Environment survey (Ubuntu 24.04, 4 vCPU, 15 GiB RAM, 60 GiB free, ffmpeg 6.1.1, Python 3.13)
- [x] Confirm the dev session is not on a paid LLM key (names checked, no values printed)
- [x] Project skeleton, `.gitignore` that keeps media and secrets out, `.env.example`
- [x] SQLite schema (23 tables) + migration, with the duplicate-publish constraint
- [x] Game taxonomy: game / character / mode / Roblox experience as separate tables
- [x] Event vocabulary carrying an `evidence_rule` per event
- [x] `gce.rights`: three-axis evaluation, fake-permission detection (17 tests)
- [x] `gce.metadata`: title ladder and claim refusal (14 tests)
- [x] `gce.approval`: package hash, revocation, one intent per target (21 tests)
- [x] Panel auth: scrypt, server-side sessions, CSRF (6 tests)
- [x] Approval panel: queue, draft page, approve / request changes / reject (10 e2e tests)
- [x] Discovery providers: Wikimedia Commons, archive.org, YouTube CC (search only)
- [x] Scan orchestrator with daily ceilings, stop switch, honest blocked-vs-empty reporting
- [x] CLI: doctor, scan, sources, stop, resume, panel, panel-set-password
- [x] Creator permission workflow: draft / sent / reply with scope + evidence, attach to a
      source, and a request message that makes refusing easy (16 tests)
- [x] `format_references` table for studying a reel's format with no file column, so a
      studied reel cannot feed a render
- [x] CLI: perm-new, perm-sent, perm-reply, perm-list

## Blocked
- [ ] **Run a real scan with results.** The dev container's network policy refuses
      `commons.wikimedia.org` and `archive.org` (HTTP 403 at the proxy). The scan
      runs and reports the block; it finds nothing because it cannot connect.
      Unblocks by running `python3 -m gce.cli scan` on a normal network.
- [ ] **Verify publisher policies** for Roblox, Supercell and Moonton against
      their live pages. All three are `UNVERIFIED`, so no source can become
      USABLE yet. This is deliberate.
- [ ] **Three real previews.** Needs a reachable source and stage 3.

## Decided against
- [x] Downloading other people's YouTube / Instagram videos to re-edit and re-publish.
      Both platforms forbid the download, the recording is a third party's copyright, and
      Content ID / Instagram matching claim such uploads - so it works against the revenue
      goal rather than for it. Routes 1-3 in README replace it.

## Done (stage 3-6 pass)
- [x] Versioned migrations, including a table rebuild that made `assets.source_id`
      nullable without losing a row, so local imports and own recordings work
- [x] `gce.ingest`: local / URL / storage input, size, suffix, stream, duration and
      real decode checks, sha256 dedupe, and the PUBLISHABLE vs LOCAL_ONLY decision
- [x] A blocked URL (401/403) parks the source instead of being worked around
- [x] `gce.analyze`: scene cuts (PySceneDetect), motion magnitude / centroid / spread
      (OpenCV), audio loudness, ranked non-overlapping windows, no event claims
- [x] `gce.edit`: `fit_blur` / `fit_pad` / `crop_safe`, horizontal sources never blind
      cropped, 1080x1920 H.264 + AAC, QA report, preview frame, three sidecar files
- [x] `gce.pipeline`: one worker with a render lock, ceilings and the stop switch
- [x] Panel shows publish scope and refuses approval for a LOCAL_ONLY asset while
      still serving the private preview
- [x] `gce.publish`: queue worker, seven-gate chain, DRY_RUN stops at the network
      boundary, reconciliation for PUBLISH_UNKNOWN, honest unimplemented adapters
- [x] `gce.storage`: real local backend, Drive backend that refuses rather than pretends
- [x] CLI: import-file, fetch-url, make-test-video, pipeline, candidates, drafts,
      queue, intents, storage

## Next
- [ ] Measure clip-selection quality against real gameplay; the scoring is unvalidated
- [ ] Verify YouTube / Instagram current rules and limits against their live docs
- [ ] YouTube OAuth + resumable upload behind the existing adapter interface
- [ ] Instagram container flow behind the same interface
- [ ] Google Drive backend (the interface and folder layout already exist)
- [ ] OS scheduler wiring (cron / launchd / Task Scheduler) honouring windows and caps
- [ ] Temp-file cleaner for TMP_MAX_BYTES / TMP_MAX_AGE_HOURS
- [ ] Metrics snapshots, only what the APIs actually expose


---

## 2026-12-11 teslimatı

### Tamamlandı ve canlı doğrulandı

- [x] Gerçek/simülasyon ayrımı (migration 5, üç ayrı koruma)
- [x] `yt-simulated-1` işaretlendi, niyeti PENDING'e döndü
- [x] Teknik test asset'i canlı yayına yetki vermiyor (DRY_RUN kapalıyken reddedildi)
- [x] Yalnızca GERÇEK yayın bir niyeti kapatıyor (simülasyon tekrar denemeyi engellemiyor)
- [x] Sağlayıcı kaydı; bir engel diğerlerini durdurmuyor (gerçek tarama ile ölçüldü)
- [x] Türkçe, mobil uyumlu panel (640px altında tablolar etiketli satıra dönüyor)
- [x] Panelde: bulunan videolar, editler, önizleme, metinler, kararlar, takvim, sonuçlar
- [x] Testler üretim veritabanına dokunamaz (koruma kasıtlı ihlalle sınandı)
- [x] `Team Wipe`, `Epic Escape`, `Close Call` olayları + Türkçe kanıt eşleşmesi

### Tamamlandı, yerel sahte sunucuya karşı test edildi, CANLI DENENMEDİ

- [x] YouTube Data API v3: devam ettirilebilir yükleme, işlenme kontrolü, reddi ayırma
- [x] Instagram Graph API: REELS konteyner akışı, durum beklemesi, yayın
- [x] OAuth: loopback akışı, sessiz token yenileme, git dışı saklama
- [x] Google Drive: kota korumalı yedekleme (256 MB pay)
- [x] `yt-connect`, `ig-connect`, `drive-connect`, `accounts` komutları

### Gerçek kullanıcı erişimi bekleyen (kod tarafında yapılacak bir şey yok)

- [ ] **YouTube API anahtarı** — keşif için. Ücretsiz, kart istemez.
      `youtube.googleapis.com` erişilebilir olduğu ölçüldü; tek eksik anahtar.
- [ ] **YouTube OAuth** — yükleme için. Tarayıcı gerekir → `docs/OAUTH.md`
- [ ] **Instagram Business hesabı + token + herkese açık medya URL'si**
- [ ] **Açık lisanslı arşivlere ağ erişimi** — Wikimedia / Archive.org /
      SepiaSearch bu oturumun proxy'sinde 403. Kod hazır, erişim kapalı.

### Sıradaki geliştirme

- [ ] Gerçek oyun kaydı üzerinde klip seçimi kalitesini ölçmek
- [ ] `TMP_MAX_BYTES` için geçici dosya temizleyici
- [ ] Yayın sonrası metrik anlık görüntüleri
- [ ] YouTube yükleme devam ettirme (`resume_offset` yazıldı, akışa bağlanmadı)
