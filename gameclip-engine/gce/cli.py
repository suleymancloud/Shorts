"""Command line entry point."""
from __future__ import annotations

import argparse
import getpass
import secrets
import sys
from pathlib import Path

from . import config, db, games, ingest, permissions, pipeline, publish, scan, storage


def _conn(cfg):
    conn = db.open_db(cfg.db_path)
    games.seed(conn)
    return conn


def cmd_doctor(cfg, args) -> int:
    import shutil
    print("GameClip Engine doctor")
    print(f"  db                 : {cfg.db_path}")
    print(f"  DRY_RUN            : {cfg.dry_run}")
    print(f"  approval gate      : {'ACTIVE' if cfg.approval_gate_active else 'OFF'}")
    print(f"  PAID_SERVICES      : {cfg.paid_services_enabled} (budget {cfg.paid_api_budget})")
    for tool in ("ffmpeg", "ffprobe"):
        print(f"  {tool:<19}: {shutil.which(tool) or 'MISSING - required'}")
    paid = config.detect_paid_llm_keys()
    print(f"  paid LLM key vars  : {', '.join(paid) if paid else 'none set (good)'}")
    for w in cfg.warnings:
        print(f"  WARNING: {w}")
    conn = _conn(cfg)
    stopped, why = db.is_stopped(conn)
    print(f"  stop switch        : {'ON - ' + (why or '') if stopped else 'off'}")
    print(f"  pending review     : {db.pending_review_count(conn)}/{cfg.max_pending_review}")
    print(f"  drafts today       : {db.drafts_created_today(conn)}/{cfg.max_drafts_per_day}")
    for p in ("wikimedia", "archiveorg", "youtube_cc"):
        print(f"  {p:<19}: {db.requests_today(conn, p)}/{cfg.max_search_requests_per_day}"
              f" requests used today")
    return 0


def cmd_scan(cfg, args) -> int:
    conn = _conn(cfg)
    report = scan.run(conn, cfg,
                      games=args.game or None,
                      providers=args.provider or None)
    print(report.to_json())
    t = report.totals
    print(f"\n-- summary -- requests={t['requests']} candidates={t['candidates']} "
          f"usable={t['usable']} pending={t['pending']} rejected={t['rejected']}")
    for p in report.providers:
        if p.blocked_reason:
            print(f"   {p.provider}: BLOCKED - {p.blocked_reason}")
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(report.to_json())
        print(f"   report written to {args.out}")
    return 0


def cmd_sources(cfg, args) -> int:
    conn = _conn(cfg)
    rows = conn.execute(
        "SELECT s.id,s.provider,s.status,s.license_code,s.acquisition_method,"
        "s.page_url,g.name AS game FROM sources s LEFT JOIN games g ON g.id=s.game_id "
        "ORDER BY s.id DESC LIMIT ?", (args.limit,)).fetchall()
    if not rows:
        print("no sources recorded yet")
        return 0
    for r in rows:
        print(f"[{r['id']:>4}] {r['status']:<24} {r['provider']:<11} "
              f"{(r['license_code'] or '-'):<13} {r['acquisition_method']:<14} "
              f"{r['game'] or '-'}  {r['page_url']}")
    return 0


def cmd_stop(cfg, args) -> int:
    conn = _conn(cfg)
    db.set_stopped(conn, True, args.reason)
    db.audit(conn, "owner", "stop_switch_on", detail=args.reason)
    print(f"stop switch ON: {args.reason}")
    return 0


def cmd_resume(cfg, args) -> int:
    conn = _conn(cfg)
    db.set_stopped(conn, False, None)
    db.audit(conn, "owner", "stop_switch_off")
    print("stop switch off")
    return 0


def cmd_panel_set_password(cfg, args) -> int:
    from .panel.auth import hash_password
    import getpass
    pw = getpass.getpass("new panel password: ")
    if len(pw) < 10:
        print("refused: use at least 10 characters", file=sys.stderr)
        return 2
    print("\nPut these two lines in your .env (the secret is shown once):\n")
    print(f"PANEL_PASSWORD_HASH={hash_password(pw)}")
    print(f"PANEL_SESSION_SECRET={secrets.token_urlsafe(32)}")
    return 0


def cmd_panel(cfg, args) -> int:
    from .panel.app import serve
    return serve(cfg)



def cmd_perm_new(cfg, args) -> int:
    conn = _conn(cfg)
    rid = permissions.draft_request(
        conn, creator=args.creator, game_slug=args.game,
        contact_route=args.route, contact_value=args.contact,
        channel_url=args.channel, discovered_via=args.via)
    db.audit(conn, "owner", "permission_draft", f"permission:{rid}", args.creator)
    print(f"permission request #{rid} drafted for {args.creator} ({args.game})")
    print("\nMessage to send:\n")
    print(permissions.render_message(conn, rid, args.owner))
    print(f"After you send it:  python3 -m gce.cli perm-sent {rid}")
    return 0


def cmd_perm_sent(cfg, args) -> int:
    conn = _conn(cfg)
    permissions.mark_sent(conn, args.id)
    db.audit(conn, "owner", "permission_sent", f"permission:{args.id}")
    print(f"#{args.id} marked SENT. Nothing is usable until a reply is recorded.")
    return 0


def cmd_perm_reply(cfg, args) -> int:
    conn = _conn(cfg)
    if args.refused:
        state = permissions.record_reply(conn, args.id, granted=False,
                                         evidence_url=args.evidence_url,
                                         evidence_note=args.note)
    else:
        grant = permissions.Grant(commercial_edit=args.edit, republish=args.republish,
                                  monetise=args.monetise,
                                  attribution_required=not args.no_attribution)
        state = permissions.record_reply(
            conn, args.id, granted=True, grant=grant,
            evidence_url=args.evidence_url, evidence_note=args.note,
            file_delivery=args.delivery, expires_at=args.expires)
    ok, why = permissions.usable_permission(conn, args.id)
    db.audit(conn, "owner", "permission_reply", f"permission:{args.id}", state)
    print(f"#{args.id} -> {state}; usable: {ok} ({why})")
    return 0


def cmd_perm_list(cfg, args) -> int:
    conn = _conn(cfg)
    rows = conn.execute(
        "SELECT p.id,p.creator,p.state,p.scope_commercial_edit,p.scope_republish,"
        "p.scope_monetise,g.name AS game FROM permission_requests p "
        "LEFT JOIN games g ON g.id=p.game_id ORDER BY p.id").fetchall()
    if not rows:
        print("no permission requests yet")
        return 0
    for r in rows:
        ok, why = permissions.usable_permission(conn, r["id"])
        scopes = "".join(c if r[k] else "-" for c, k in (
            ("E", "scope_commercial_edit"), ("R", "scope_republish"),
            ("M", "scope_monetise")))
        print(f"[{r['id']:>3}] {r['state']:<9} {scopes}  {r['creator'][:24]:<24} "
              f"{(r['game'] or '-')[:16]:<16} {'USABLE' if ok else why}")
    return 0



def _basis_kwargs(args) -> dict:
    return dict(
        rights_basis=args.basis,
        licence_allows_commercial=bool(args.licence_commercial),
        publisher_policy_state=args.publisher_state,
        permission_id=args.permission,
        music_status=args.music,
        creator=args.creator,
        attribution_text=args.attribution,
        rights_evidence_url=args.evidence_url,
        label=args.label,
    )


def _report_ingest(res) -> None:
    print(f"asset #{res.asset_id}  {res.path}")
    print(f"  sha256       : {res.sha256}")
    p = res.probe
    print(f"  media        : {p.width}x{p.height} {p.fps}fps {p.duration_s:.2f}s "
          f"{p.video_codec}/{p.audio_codec or 'no audio'} ({p.container})")
    print(f"  publish scope: {res.publish_scope}")
    print(f"  why          : {res.scope_reason}")
    if res.duplicate_of:
        print(f"  NOTE         : identical bytes already stored as asset "
              f"#{res.duplicate_of}; no new row was created")


def cmd_import_file(cfg, args) -> int:
    conn = _conn(cfg)
    try:
        res = ingest.from_local(conn, args.path, **_basis_kwargs(args))
    except (ingest.IngestRefused, ingest.IngestBlocked) as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    _report_ingest(res)
    db.audit(conn, "owner", "import_file", f"asset:{res.asset_id}", str(args.path))
    return 0


def cmd_fetch_url(cfg, args) -> int:
    conn = _conn(cfg)
    dest = cfg.data_dir / "sources"
    try:
        res = ingest.from_url(conn, args.url, dest, **_basis_kwargs(args))
    except ingest.IngestBlocked as e:
        print(f"blocked at source: {e}", file=sys.stderr)
        if args.source_id:
            ingest.park_source(conn, args.source_id, str(e))
            print(f"source #{args.source_id} parked; the scan moves on to other candidates")
        return 3
    except ingest.IngestRefused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    _report_ingest(res)
    db.audit(conn, "owner", "fetch_url", f"asset:{res.asset_id}", args.url)
    return 0


def cmd_make_test_video(cfg, args) -> int:
    """A locally generated clip for verifying the render and the panel.

    It is NOT game footage and is labelled TECHNICAL TEST VIDEO everywhere.
    """
    import subprocess
    from . import media as _m
    out = Path(args.out or (cfg.data_dir / "testsrc" / "technical_test_1080x608.mp4"))
    out.parent.mkdir(parents=True, exist_ok=True)
    w, h, dur = args.width, args.height, args.seconds
    # a horizontal, moving, HUD-like picture so the layout logic is exercised
    vf = (rf"testsrc2=size={w}x{h}:rate=30:duration={dur},"
          rf"drawbox=x='if(lt(mod(t\,6)\,3), 40+60*t, {w}-220-60*t)':y={h}-140:"
          rf"w=180:h=100:color=red@0.65:t=fill,"
          rf"drawbox=x=20:y=20:w=260:h=70:color=black@0.55:t=fill")
    cmd = [_m.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", vf,
           "-f", "lavfi", "-i", f"sine=frequency=330:duration={dur}",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", "22",
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", str(out)]
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    if r.returncode != 0:
        print(f"ffmpeg failed: {r.stderr[:400]}", file=sys.stderr)
        return 2
    print(f"TECHNICAL TEST VIDEO written: {out}")
    print("This is a synthetic ffmpeg pattern. It is not a game clip and proves")
    print("nothing about source discovery or clip-selection quality.")
    print(f"\nImport it with:\n  python3 -m gce.cli import-file {out} "
          f"--basis own_recording --publisher-state PERMITS "
          f"--label 'TECHNICAL TEST VIDEO'")
    return 0


def cmd_pipeline(cfg, args) -> int:
    conn = _conn(cfg)
    try:
        res = pipeline.process_asset(
            conn, cfg, args.asset, clip_s=args.clip_seconds, layout=args.layout,
            edit_profile=args.profile, game=args.game, character=args.character,
            candidate_index=args.candidate)
    except pipeline.PipelineBusy as e:
        print(f"busy: {e}", file=sys.stderr)
        return 4
    except pipeline.PipelineRefused as e:
        print(f"refused: {e}", file=sys.stderr)
        return 2
    print(f"draft #{res.draft_id}  \"{res.title}\"")
    print(f"  window      : {res.start_s:.2f}s -> {res.end_s:.2f}s "
          f"({res.end_s - res.start_s:.2f}s), candidate #{res.candidate_id}")
    print(f"  video       : {res.video_path}")
    print(f"  preview     : {res.preview_path}")
    for k, v in res.sidecars.items():
        print(f"  {k:<12}: {v}")
    print(f"  QA          : {'all checks passed' if res.qa['all_passed'] else 'FAILED ' + str(res.qa['failed'])}")
    print(f"  layout      : {res.qa['layout']}  upscaled={res.qa['upscaled_from_source']}")
    if res.publish_blocked_reason:
        print(f"  PUBLISHING  : BLOCKED - {res.publish_blocked_reason}")
    else:
        print("  PUBLISHING  : open, pending your approval in the panel")
    print(f"\nReview it at http://{cfg.panel_host}:{cfg.panel_port}/draft/{res.draft_id}")
    return 0


def cmd_candidates(cfg, args) -> int:
    conn = _conn(cfg)
    rows = conn.execute(
        "SELECT id,start_s,end_s,score,signals FROM clip_candidates WHERE asset_id=? "
        "ORDER BY score DESC", (args.asset,)).fetchall()
    if not rows:
        print("no candidates measured for that asset yet")
        return 0
    import json as _j
    for r in rows:
        sig = _j.loads(r["signals"])
        print(f"[{r['id']:>4}] {r['start_s']:>7.2f}-{r['end_s']:<7.2f} score={r['score']:<7} "
              f"motion={sig.get('motion_mean','-')} peak={sig.get('motion_peak','-')} "
              f"cuts/10s={sig.get('cuts_per_10s','-')} audio={sig.get('audio_mean_dbfs','-')}dB")
    print("\nScores are relative inside this one video and are measured signals only.")
    print("No automatic Penta Kill / 1v5 detection exists; events stay unverified.")
    return 0


def cmd_drafts(cfg, args) -> int:
    conn = _conn(cfg)
    rows = conn.execute(
        "SELECT d.id,d.status,d.layout,d.version,d.publish_blocked_reason,"
        "a.label,a.publish_scope,m.youtube_title,m.verification_status "
        "FROM drafts d JOIN assets a ON a.id=d.asset_id "
        "LEFT JOIN draft_metadata m ON m.draft_id=d.id ORDER BY d.id DESC LIMIT ?",
        (args.limit,)).fetchall()
    if not rows:
        print("no drafts yet")
        return 0
    for r in rows:
        tag = f" [{r['label']}]" if r["label"] else ""
        blocked = " PUBLISH-BLOCKED" if r["publish_blocked_reason"] else ""
        print(f"[{r['id']:>4}] {r['status']:<18} {r['publish_scope']:<12} "
              f"{(r['verification_status'] or '-'):<18} {r['layout'] or '-':<10} "
              f"{r['youtube_title'] or '-'}{tag}{blocked}")
    return 0


def cmd_storage(cfg, args) -> int:
    b = storage.backend_for(cfg)
    print(f"STORAGE_BACKEND={cfg.storage_backend} -> {b.describe()}")
    if cfg.storage_backend == "drive":
        print("Drive is not implemented; nothing has been synced.")
    return 0



def cmd_queue(cfg, args) -> int:
    conn = _conn(cfg)
    report = publish.run_queue(conn, cfg, platform=args.platform)
    if report.stopped_reason:
        print(report.stopped_reason)
    if not report.outcomes:
        print("nothing claimable in the publish queue")
        return 0
    for o in report.outcomes:
        print(f"[{o.intent_id:>4}] {o.platform:<10} {o.account_id:<22} {o.result:<10} "
              f"{o.detail}")
    if cfg.dry_run:
        print("\nDRY_RUN is on: every gate above was checked for real, and no upload,")
        print("container, schedule or publish call was made.")
    if args.out:
        Path(args.out).write_text(report.to_json(), encoding="utf-8")
        print(f"report written to {args.out}")
    return 0


def cmd_intents(cfg, args) -> int:
    conn = _conn(cfg)
    rows = conn.execute(
        "SELECT i.id,i.platform,i.account_id,i.state,i.attempts,i.last_error,"
        "i.not_before,a.draft_id,a.revoked_at,p.remote_media_id "
        "FROM publish_intents i JOIN approvals a ON a.id=i.approval_id "
        "LEFT JOIN publications p ON p.intent_id=i.id ORDER BY i.id DESC LIMIT ?",
        (args.limit,)).fetchall()
    if not rows:
        print("no publish intents yet")
        return 0
    for r in rows:
        live = "revoked" if r["revoked_at"] else "live"
        print(f"[{r['id']:>4}] draft {r['draft_id']:<4} {r['platform']:<10} "
              f"{r['state']:<16} approval:{live:<8} attempts={r['attempts']} "
              f"{r['remote_media_id'] or ''}")
        if r["last_error"]:
            print(f"        last: {r['last_error'][:110]}")
    return 0



# ------------------------------------------------------- account connection
def cmd_yt_connect(cfg, args) -> int:
    """Link the YouTube channel. Needs a browser, so it runs on YOUR machine."""
    import webbrowser
    from .platforms import oauth
    from .platforms.youtube import YouTubeClient

    client_id = args.client_id or input("OAuth client id: ").strip()
    client_secret = args.client_secret or getpass.getpass("OAuth client secret: ").strip()
    if not client_id or not client_secret:
        print("refused: both the client id and the secret are required", file=sys.stderr)
        return 2
    redirect = f"http://127.0.0.1:{args.port}/"
    state = oauth.new_state()
    scopes = (oauth.YOUTUBE_UPLOAD_SCOPE, oauth.YOUTUBE_READONLY_SCOPE)
    url = oauth.authorize_url(client_id, redirect, scopes, state)

    print("\nTarayicida su adresi acin ve kanal sahibi hesapla giris yapin:\n")
    print(f"  {url}\n")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:                                    # noqa: BLE001
            pass
    print(f"Yanit {redirect} adresinde bekleniyor...")
    try:
        code = oauth.wait_for_code(args.port, state)
    except Exception as e:                                   # noqa: BLE001
        print(f"baglanti kurulamadi: {e}", file=sys.stderr)
        return 1

    token = oauth.exchange_code(client_id, client_secret, code, redirect, scopes)
    oauth.save(cfg.youtube_token_path, token)
    who = YouTubeClient(cfg.youtube_token_path).whoami()
    token.account_hint = who["title"]
    oauth.save(cfg.youtube_token_path, token)
    print(f"\nBagli kanal: {who['title']}  ({who['channel_id']})")
    print(f"Token: {cfg.youtube_token_path}  (git disinda, kimseye gosterilmez)")
    print(f"\n.env dosyaniza ekleyin:\n  YOUTUBE_CHANNEL_ID={who['channel_id']}")
    return 0


def cmd_ig_connect(cfg, args) -> int:
    """Store a long-lived Instagram token. Meta issues it; this only files it."""
    from .platforms.instagram import InstagramClient

    token = args.token or getpass.getpass("Instagram long-lived access token: ").strip()
    if not token:
        print("refused: no token given", file=sys.stderr)
        return 2
    ig_user = args.ig_user_id or cfg.ig_user_id
    if not ig_user:
        print("refused: pass --ig-user-id or set IG_USER_ID", file=sys.stderr)
        return 2
    who = InstagramClient(ig_user, token).whoami()
    path = Path(cfg.ig_token_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(token, encoding="utf-8")
    try:
        import stat as _stat
        path.chmod(_stat.S_IRUSR | _stat.S_IWUSR)
    except OSError:
        pass
    print(f"Bagli hesap: @{who['username']}  ({who.get('account_type')})")
    print(f"Token: {path}  (git disinda)")
    if not cfg.ig_public_media_base_url:
        print("\nUYARI: IG_PUBLIC_MEDIA_BASE_URL bos. Instagram videoyu HTTP ile ceker,")
        print("dosya yuklemesi kabul etmez. Bu ayar olmadan Reels yayini yapilamaz.")
    return 0


def cmd_drive_connect(cfg, args) -> int:
    """Link Google Drive for backup. Same browser step as yt-connect."""
    import webbrowser
    from .platforms import oauth
    from .platforms.drive import DriveClient

    client_id = args.client_id or input("OAuth client id: ").strip()
    client_secret = args.client_secret or getpass.getpass("OAuth client secret: ").strip()
    if not client_id or not client_secret:
        print("refused: both the client id and the secret are required", file=sys.stderr)
        return 2
    redirect = f"http://127.0.0.1:{args.port}/"
    state = oauth.new_state()
    scopes = (oauth.DRIVE_FILE_SCOPE,)
    url = oauth.authorize_url(client_id, redirect, scopes, state)
    print(f"\nTarayicida acin:\n\n  {url}\n")
    if not args.no_browser:
        try:
            webbrowser.open(url)
        except Exception:                                    # noqa: BLE001
            pass
    code = oauth.wait_for_code(args.port, state)
    token = oauth.exchange_code(client_id, client_secret, code, redirect, scopes)
    oauth.save(cfg.drive_token_path, token)
    q = DriveClient(cfg.drive_token_path, cfg.drive_folder_id).quota()
    if q["free"] is None:
        print(f"Bagli: {q['user']} - depolama siniri bildirilmedi")
    else:
        print(f"Bagli: {q['user']} - {q['free'] / 1e9:.1f} GB bos / "
              f"{q['limit'] / 1e9:.1f} GB")
    print(f"Token: {cfg.drive_token_path}  (git disinda)")
    print("Kullanmak icin .env: STORAGE_BACKEND=drive")
    return 0


def cmd_selftest(cfg, args) -> int:
    """Bir makinede kurulumun gercekten calistigini olcer.

    Her satir ya OK ya EKSIK ya da ENGELLI. Hicbir satir tahmine dayanmaz:
    ya calistirilir ya baglanilir. Yayin cagrisi yapilmaz; bu bir kurulum
    testi, yayin testi degil.
    """
    import shutil
    import socket
    import subprocess

    from .discovery.base import preflight
    from .scan import PROVIDERS

    fails: list[str] = []
    warns: list[str] = []

    def line(name: str, ok: bool, detail: str = "", critical: bool = True) -> None:
        tag = "OK     " if ok else ("EKSIK  " if critical else "UYARI  ")
        print(f"  [{tag}] {name:<34} {detail}")
        if not ok:
            (fails if critical else warns).append(name)

    print("GameClip Engine kurulum testi\n")
    print(" 1) Yerel araclar")
    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        ver = ""
        if path:
            try:
                out = subprocess.run([path, "-version"], capture_output=True,
                                     text=True, timeout=20).stdout
                ver = out.splitlines()[0][:60] if out else ""
            except Exception as e:                            # noqa: BLE001
                ver = f"calistirilamadi: {type(e).__name__}"
                path = None
        line(tool, bool(path), ver or "bulunamadi")

    print(f" 2) Veritabani ({cfg.db_path})")
    try:
        conn = _conn(cfg)
        n = conn.execute("SELECT COUNT(*) c FROM games").fetchone()["c"]
        bad = conn.execute("PRAGMA foreign_key_check").fetchall()
        line("acilis ve goc", True, f"{n} oyun kayitli")
        line("foreign key butunlugu", not bad,
             "temiz" if not bad else f"{len(bad)} kirik baglanti")
        stopped, why = db.is_stopped(conn)
        line("durdurma anahtari", not stopped,
             "kapali" if not stopped else f"ACIK - {why}", critical=False)
    except Exception as e:                                    # noqa: BLE001
        line("acilis ve goc", False, f"{type(e).__name__}: {e}")

    print(" 3) Guvenlik kilitleri")
    line("onay kapisi", cfg.approval_gate_active,
         "ACIK - onaysiz yayin yok" if cfg.approval_gate_active
         else "KAPALI - acilmali")
    paid = config.detect_paid_llm_keys()
    line("ucretli API anahtari yok", not paid,
         "temiz" if not paid else f"ayarli: {', '.join(paid)}")
    line("ucretli servisler kapali", not cfg.paid_services_enabled,
         f"PAID_SERVICES_ENABLED={cfg.paid_services_enabled}")

    print(" 4) Panel")
    have_pw = bool(cfg.panel_password_hash)
    line("panel sifresi ayarli", have_pw,
         "ayarli" if have_pw else "gce panel-set-password ile ayarlayin")
    try:
        with socket.socket() as sk:
            sk.settimeout(1)
            busy = sk.connect_ex((cfg.panel_host, cfg.panel_port)) == 0
        line(f"port {cfg.panel_port}", True,
             "panel zaten calisiyor" if busy else "bos, panel baslatilabilir",
             critical=False)
    except Exception as e:                                    # noqa: BLE001
        line(f"port {cfg.panel_port}", False, f"{type(e).__name__}", critical=False)

    print(" 5) Kaynak saglayicilari (gercek baglanti denemesi)")
    for name in PROVIDERS:
        mod = __import__(f"gce.discovery.{name}", fromlist=["HOST"])
        host = getattr(mod, "HOST", None)
        if not host:
            line(name, True, "host bu saglayici icin sabit degil", critical=False)
            continue
        ok, why = preflight(host)
        line(name, ok, f"{host}: {'erisilebilir' if ok else why}", critical=False)

    print(" 6) Yayin hesaplari")
    from .platforms import oauth
    try:
        tok = oauth.load(cfg.youtube_token_path)
        line("youtube", True, tok.account_hint or "bagli", critical=False)
    except Exception:                                         # noqa: BLE001
        line("youtube", False, "bagli degil - gce yt-connect", critical=False)
    ig_ok = Path(cfg.ig_token_path).is_file() and bool(cfg.ig_user_id)
    line("instagram", ig_ok,
         f"mod={cfg.ig_upload_mode} giris={cfg.ig_login_type}" if ig_ok
         else "bagli degil - gce ig-connect", critical=False)
    line("google drive", Path(cfg.drive_token_path).is_file(),
         "bagli" if Path(cfg.drive_token_path).is_file()
         else "bagli degil - gce drive-connect", critical=False)
    print(f"  [       ] {'DRY_RUN':<34} {cfg.dry_run} "
          f"{'(acikken hicbir yayin cagrisi yapilmaz)' if cfg.dry_run else ''}")

    print()
    if fails:
        print(f"SONUC: {len(fails)} zorunlu madde eksik -> {', '.join(fails)}")
        print("Bunlar duzelmeden otomasyon calistirilmamali.")
        return 1
    if warns:
        print(f"SONUC: zorunlu her madde tamam. {len(warns)} uyari: "
              f"{', '.join(warns)}")
    else:
        print("SONUC: her madde tamam.")
    print("Not: bu test hicbir yayin cagrisi yapmadi.")
    return 0


def cmd_eligibility(cfg, args) -> int:
    """Hak durumu ve para kazanma uygunlugunu AYRI raporlar."""
    from . import eligibility
    conn = _conn(cfg)
    text = eligibility.to_text(eligibility.survey(conn))
    print(text)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(text + "\n")
        print(f"\n   rapor yazildi: {args.out}")
    return 0


def cmd_accounts(cfg, args) -> int:
    """What is actually connected. Never prints a token."""
    from .platforms import oauth
    print("Hesap baglantilari")
    try:
        tok = oauth.load(cfg.youtube_token_path)
        print(f"  youtube   : BAGLI    {tok.account_hint or '(kanal adi kayitli degil)'}"
              f"  son gecerlilik {tok.expires_at}")
    except Exception as e:                                   # noqa: BLE001
        print(f"  youtube   : BAGLI DEGIL  ({type(e).__name__})")
    ig = Path(cfg.ig_token_path)
    print(f"  instagram : {'BAGLI' if ig.is_file() and ig.read_text().strip() else 'BAGLI DEGIL'}"
          f"  user id {cfg.ig_user_id or '-'}")
    print(f"  ig public url : {cfg.ig_public_media_base_url or 'AYARLANMADI (Reels kapali)'}")
    print(f"  drive     : {'BAGLI' if Path(cfg.drive_token_path).is_file() else 'BAGLI DEGIL'}"
          f"  klasor {cfg.drive_folder_id or '-'}")
    print(f"\n  DRY_RUN   : {cfg.dry_run}  (acikken hicbir yayin cagrisi yapilmaz)")
    return 0


def main(argv: list[str] | None = None) -> int:
    cfg = config.load()
    ap = argparse.ArgumentParser(prog="gce", description="GameClip Engine")
    sub = ap.add_subparsers(dest="cmd", required=True)

    sub.add_parser("doctor").set_defaults(fn=cmd_doctor)
    sub.add_parser("selftest",
                   help="kurulumu uctan uca olc; yayin yapmaz"
                   ).set_defaults(fn=cmd_selftest)

    p = sub.add_parser("scan", help="real source discovery")
    p.add_argument("--game", action="append", help="game slug; repeatable")
    p.add_argument("--provider", action="append",
                   help="repeatable: " + "|".join(scan.PROVIDERS))
    p.add_argument("--out", help="write the JSON report here")
    p.set_defaults(fn=cmd_scan)

    p = sub.add_parser("eligibility",
                       help="hak durumu ve para kazanma uygunlugu, ayri ayri")
    p.add_argument("--out", help="raporu bu dosyaya da yaz")
    p.set_defaults(fn=cmd_eligibility)

    p = sub.add_parser("sources")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(fn=cmd_sources)

    p = sub.add_parser("stop", help="halt all outbound work")
    p.add_argument("reason")
    p.set_defaults(fn=cmd_stop)
    sub.add_parser("resume").set_defaults(fn=cmd_resume)

    sub.add_parser("panel-set-password").set_defaults(fn=cmd_panel_set_password)
    sub.add_parser("panel").set_defaults(fn=cmd_panel)

    p = sub.add_parser("perm-new", help="draft a creator permission request")
    p.add_argument("creator")
    p.add_argument("--game", required=True, help="game slug")
    p.add_argument("--route", default="youtube_about",
                   help="youtube_about|ig_dm|email|other")
    p.add_argument("--contact")
    p.add_argument("--channel")
    p.add_argument("--via", help="which provider surfaced this creator")
    p.add_argument("--owner", default="the channel owner", help="your name for the message")
    p.set_defaults(fn=cmd_perm_new)

    p = sub.add_parser("perm-sent")
    p.add_argument("id", type=int)
    p.set_defaults(fn=cmd_perm_sent)

    p = sub.add_parser("perm-reply", help="record what the creator actually said")
    p.add_argument("id", type=int)
    p.add_argument("--refused", action="store_true")
    p.add_argument("--edit", action="store_true", help="granted: commercial editing")
    p.add_argument("--republish", action="store_true", help="granted: republishing")
    p.add_argument("--monetise", action="store_true", help="granted: monetisation")
    p.add_argument("--no-attribution", action="store_true")
    p.add_argument("--evidence-url")
    p.add_argument("--note", help="paste the reply text")
    p.add_argument("--delivery", help="how the file will be handed over")
    p.add_argument("--expires", help="UTC, if the permission is time limited")
    p.set_defaults(fn=cmd_perm_reply)

    sub.add_parser("perm-list").set_defaults(fn=cmd_perm_list)

    def add_rights_flags(sp):
        sp.add_argument("--basis", default="UNKNOWN",
                        help="open_licence|creator_permission|own_recording|"
                             "provider_terms|UNKNOWN")
        sp.add_argument("--licence-commercial", action="store_true",
                        help="the recorded licence/terms cover commercial republication")
        sp.add_argument("--publisher-state", default="UNVERIFIED",
                        help="UNVERIFIED|PERMITS|PERMITS_WITH_CONDITIONS|RESTRICTED|FORBIDS")
        sp.add_argument("--permission", type=int, help="permission_requests id")
        sp.add_argument("--music", default="UNKNOWN",
                        help="UNKNOWN|NONE|GAME_AUDIO_ONLY|LICENSED_FREE|THIRD_PARTY")
        sp.add_argument("--creator")
        sp.add_argument("--attribution")
        sp.add_argument("--evidence-url")
        sp.add_argument("--label", help="e.g. 'TECHNICAL TEST VIDEO'")

    p = sub.add_parser("import-file", help="take in a local file")
    p.add_argument("path")
    add_rights_flags(p)
    p.set_defaults(fn=cmd_import_file)

    p = sub.add_parser("fetch-url", help="fetch a direct media URL the provider permits")
    p.add_argument("url")
    p.add_argument("--source-id", type=int, help="park this source if the fetch is blocked")
    add_rights_flags(p)
    p.set_defaults(fn=cmd_fetch_url)

    p = sub.add_parser("make-test-video",
                       help="generate a clearly labelled technical test clip")
    p.add_argument("--out")
    p.add_argument("--width", type=int, default=1280)
    p.add_argument("--height", type=int, default=720)
    p.add_argument("--seconds", type=int, default=70)
    p.set_defaults(fn=cmd_make_test_video)

    p = sub.add_parser("pipeline", help="candidates -> render -> draft -> review")
    p.add_argument("asset", type=int)
    p.add_argument("--clip-seconds", type=float, default=30.0)
    p.add_argument("--layout", help="fit_blur|fit_pad|crop_safe")
    p.add_argument("--profile", default="single_moment",
                   help="single_moment|short_montage|verified_streak")
    p.add_argument("--game")
    p.add_argument("--character")
    p.add_argument("--candidate", type=int, default=0,
                   help="which ranked candidate to render, 0 = best measured")
    p.set_defaults(fn=cmd_pipeline)

    p = sub.add_parser("candidates")
    p.add_argument("asset", type=int)
    p.set_defaults(fn=cmd_candidates)

    p = sub.add_parser("drafts")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(fn=cmd_drafts)

    sub.add_parser("storage").set_defaults(fn=cmd_storage)

    p = sub.add_parser("yt-connect", help="link the YouTube channel (needs a browser)")
    p.add_argument("--client-id", default="")
    p.add_argument("--client-secret", default="")
    p.add_argument("--port", type=int, default=8766)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(fn=cmd_yt_connect)

    p = sub.add_parser("ig-connect", help="store the Instagram long-lived token")
    p.add_argument("--token", default="")
    p.add_argument("--ig-user-id", default="")
    p.set_defaults(fn=cmd_ig_connect)

    p = sub.add_parser("drive-connect", help="link Google Drive for backup")
    p.add_argument("--client-id", default="")
    p.add_argument("--client-secret", default="")
    p.add_argument("--port", type=int, default=8767)
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(fn=cmd_drive_connect)

    sub.add_parser("accounts", help="what is connected (never prints a token)"
                   ).set_defaults(fn=cmd_accounts)

    p = sub.add_parser("queue", help="work the publish queue (DRY_RUN honoured)")
    p.add_argument("--platform", help="youtube|instagram")
    p.add_argument("--out", help="write the JSON report here")
    p.set_defaults(fn=cmd_queue)

    p = sub.add_parser("intents")
    p.add_argument("--limit", type=int, default=30)
    p.set_defaults(fn=cmd_intents)

    args = ap.parse_args(argv)
    return args.fn(cfg, args)


if __name__ == "__main__":
    raise SystemExit(main())
