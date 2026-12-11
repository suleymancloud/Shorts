"""End-to-end panel test over real HTTP against a real server thread.

The video used here is a synthetic ffmpeg-generated file. It exercises the
panel and the approval binding. It is NOT game footage and proves nothing about
clip selection quality.
"""
import json
import shutil
import subprocess
import threading
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import replace
from http.server import ThreadingHTTPServer
from pathlib import Path

import pytest

from gce import config, db, games
from gce.panel import auth
from gce.panel.app import Handler
from gce.timeutil import utc_iso

PASSWORD = "panel-test-password"


def _make_video(path: Path) -> str:
    """Synthetic 3s 1080x1920 clip. A fixture, not a game clip."""
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi",
         "-i", "testsrc=size=1080x1920:rate=30:duration=3",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=3",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac",
         "-shortest", str(path)],
        check=True)
    import hashlib
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture()
def panel(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg required")
    data_dir = tmp_path / "var"
    video = data_dir / "renders" / "d1.mp4"
    vhash = _make_video(video)

    cfg = replace(
        config.Config(),
        data_dir=data_dir, db_path=data_dir / "t.db",
        panel_user="owner",
        panel_password_hash=auth.hash_password(PASSWORD),
        panel_session_secret="test-secret",
        youtube_channel_id="UC-test-channel",
        ig_user_id="17841400000000000",
        panel_host="127.0.0.1", panel_port=0,
    )
    conn = db.open_db(cfg.db_path)
    games.seed(conn)
    conn.execute(
        "INSERT INTO sources(discovered_at,provider,page_url,status,license_code,"
        "acquisition_method,game_id,status_reason) VALUES(?,?,?,?,?,?,"
        "(SELECT id FROM games WHERE slug='mobile-legends'),?)",
        (utc_iso(), "test", "https://example.org/item/1", "USABLE", "CC-BY-4.0",
         "direct_file", "open licence + publisher policy verified (test fixture)"))
    sid = conn.execute("SELECT id FROM sources").fetchone()["id"]
    conn.execute(
        "INSERT INTO assets(source_id,path,file_sha256,bytes,duration_s,width,height,"
        "has_audio,integrity_ok,fetched_at,acquisition_method,rights_basis,"
        "publish_scope,publish_scope_reason) VALUES(?,?,?,?,?,?,?,1,1,?,?,?,?,?)",
        (sid, str(video), vhash, video.stat().st_size, 3.0, 1080, 1920, utc_iso(),
         "local_import", "open_licence", "PUBLISHABLE",
         "test fixture: open licence + publisher policy verified"))
    aid = conn.execute("SELECT id FROM assets").fetchone()["id"]
    conn.execute(
        "INSERT INTO drafts(asset_id,edit_profile,version,video_path,video_sha256,"
        "audio_sha256,status,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?,?)",
        (aid, "single_moment", 1, str(video), vhash, "a" * 64, "REVIEW_REQUIRED",
         utc_iso(), utc_iso()))
    did = conn.execute("SELECT id FROM drafts").fetchone()["id"]
    conn.execute(
        "INSERT INTO draft_metadata(draft_id,game,character,event,event_evidence,"
        "verification_status,youtube_title,youtube_description,instagram_caption,"
        "hashtags,updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
        (did, "Mobile Legends", "Miya", None, None, "UNVERIFIED",
         "Mobile Legends Miya Gameplay", "Mobile Legends Miya Gameplay",
         "Mobile Legends Miya Gameplay", json.dumps(["#MobileLegends", "#MLBB"]),
         utc_iso()))
    conn.close()

    Handler.cfg = cfg
    Handler.db_path = cfg.db_path
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}"
    yield base, cfg, did
    httpd.shutdown()


class Client:
    def __init__(self, base):
        self.base, self.cookie = base, None

    def req(self, path, data=None, method=None):
        url = self.base + path
        body = urllib.parse.urlencode(data).encode() if data else None
        r = urllib.request.Request(url, data=body, method=method or ("POST" if data else "GET"))
        if self.cookie:
            r.add_header("Cookie", self.cookie)
        try:
            resp = urllib.request.urlopen(r)
        except urllib.error.HTTPError as e:
            return e.code, e.read().decode("utf-8", "replace"), dict(e.headers)
        sc = resp.headers.get("Set-Cookie")
        if sc:
            self.cookie = sc.split(";")[0]
        return resp.status, resp.read().decode("utf-8", "replace"), dict(resp.headers)


def _no_redirect():
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *a, **k):
            return None
    return urllib.request.build_opener(NoRedirect)


def login(base, password=PASSWORD):
    """Sign in without following the redirect, so the Set-Cookie is captured."""
    c = Client(base)
    body = urllib.parse.urlencode({"user": "owner", "password": password}).encode()
    req = urllib.request.Request(base + "/login", data=body)
    try:
        resp = _no_redirect().open(req)
        headers, status = dict(resp.headers), resp.status
    except urllib.error.HTTPError as e:
        # a 303 arrives here too, because redirects are deliberately not followed
        headers, status = dict(e.headers), e.code
    cookie = (headers.get("Set-Cookie") or "").split(";")[0]
    if not cookie.startswith("gce_sid=") or cookie == "gce_sid=":
        return None, status
    c.cookie = cookie
    return c, status


# ----------------------- the tests -----------------------
def test_anonymous_is_redirected_to_login(panel):
    base, _, did = panel
    opener = _no_redirect()
    for path in ("/", f"/draft/{did}"):
        try:
            opener.open(base + path)
            pytest.fail("expected a redirect")
        except urllib.error.HTTPError as e:
            assert e.code == 303 and e.headers["Location"] == "/login"


def test_wrong_password_is_refused(panel):
    base, _, _ = panel
    c, status = login(base, "wrong-password")
    assert status == 401


def test_queue_and_draft_render(panel):
    base, cfg, did = panel
    c, status = login(base)
    assert status == 303
    code, html_, _ = c.req("/")
    assert code == 200 and "Mobile Legends Miya Gameplay" in html_
    code, html_, _ = c.req(f"/draft/{did}")
    assert code == 200
    # The panel is Turkish. The data (title, licence) stays as stored; only the
    # chrome is translated, and KULLANILABİLİR is how USABLE is shown.
    for needed in ("Onayla ve kuyruğa al", "Düzenleme iste", "Reddet",
                   "Mobile Legends Miya Gameplay", "CC-BY-4.0", "KULLANILABİLİR",
                   "kaynak sayfası", f"/media/{did}", "pencere başlangıcı"):
        assert needed in html_, needed


def test_media_is_served_from_the_data_dir(panel):
    base, cfg, did = panel
    c, _ = login(base)
    req = urllib.request.Request(base + f"/media/{did}")
    req.add_header("Cookie", c.cookie)
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200
        assert resp.headers["Content-Type"] == "video/mp4"
        assert len(resp.read()) > 1000


def test_csrf_is_required_for_a_decision(panel):
    base, cfg, did = panel
    c, _ = login(base)
    code, _, _ = c.req("/decide", {"draft_id": did, "action": "approve", "csrf": "bogus"})
    assert code == 403
    conn = db.open_db(cfg.db_path)
    assert conn.execute("SELECT COUNT(*) c FROM approvals").fetchone()["c"] == 0


def _csrf(cfg, cookie):
    sid = cookie.split("=", 1)[1]
    return auth.csrf_token(cfg.panel_session_secret, sid)


def test_approve_creates_one_approval_and_two_intents(panel):
    base, cfg, did = panel
    c, _ = login(base)
    form = {
        "csrf": _csrf(cfg, c.cookie), "draft_id": did, "action": "approve",
        "game": "Mobile Legends", "character": "Miya", "event": "Penta Kill",
        "event_evidence": "Savage notification visible, one uncut take",
        "youtube_title": "Mobile Legends Miya Penta Kill",
        "youtube_description": "Mobile Legends Miya Penta Kill",
        "instagram_caption": "Mobile Legends Miya Penta Kill",
        "hashtags": "#MobileLegends #MLBB #Miya #PentaKill",
        "t_youtube": "on", "t_instagram": "on",
        "publish_from": "2026-12-11T09:00:00Z", "publish_to": "2026-12-11T21:00:00Z",
    }
    code, _, _ = c.req("/decide", form)
    assert code == 200  # followed the redirect to /
    conn = db.open_db(cfg.db_path)
    assert conn.execute("SELECT COUNT(*) c FROM approvals WHERE revoked_at IS NULL"
                        ).fetchone()["c"] == 1
    rows = list(conn.execute("SELECT platform,state FROM publish_intents ORDER BY platform"))
    assert [(r["platform"], r["state"]) for r in rows] == [
        ("instagram", "PENDING"), ("youtube", "PENDING")]
    assert conn.execute("SELECT status FROM drafts WHERE id=?", (did,)
                        ).fetchone()["status"] == "QUEUED"
    assert conn.execute(
        "SELECT COUNT(*) c FROM audit_log WHERE action='approve'").fetchone()["c"] == 1


def test_approval_refused_when_no_target_selected(panel):
    base, cfg, did = panel
    c, _ = login(base)
    code, html_, _ = c.req("/decide", {
        "csrf": _csrf(cfg, c.cookie), "draft_id": did, "action": "approve",
        "youtube_title": "t", "youtube_description": "d", "instagram_caption": "c",
        "hashtags": ""})
    assert code == 400 and "pick at least one target" in html_
    conn = db.open_db(cfg.db_path)
    assert conn.execute("SELECT COUNT(*) c FROM approvals").fetchone()["c"] == 0


def test_request_changes_revokes_and_returns_to_review(panel):
    base, cfg, did = panel
    c, _ = login(base)
    base_form = {
        "csrf": _csrf(cfg, c.cookie), "draft_id": did,
        "game": "Mobile Legends", "character": "Miya", "event": "Penta Kill",
        "youtube_title": "Mobile Legends Miya Penta Kill",
        "youtube_description": "x", "instagram_caption": "y",
        "hashtags": "#MLBB", "t_youtube": "on",
    }
    c.req("/decide", {**base_form, "action": "approve"})
    c.req("/decide", {**base_form, "action": "changes",
                      "youtube_title": "Mobile Legends Miya Gameplay"})
    conn = db.open_db(cfg.db_path)
    assert conn.execute("SELECT status FROM drafts WHERE id=?", (did,)
                        ).fetchone()["status"] == "CHANGES_REQUESTED"
    assert conn.execute("SELECT COUNT(*) c FROM approvals WHERE revoked_at IS NULL"
                        ).fetchone()["c"] == 0
    states = {r["state"] for r in conn.execute("SELECT state FROM publish_intents")}
    assert states == {"CANCELLED"}


def test_reject_leaves_no_live_approval(panel):
    base, cfg, did = panel
    c, _ = login(base)
    c.req("/decide", {"csrf": _csrf(cfg, c.cookie), "draft_id": did, "action": "reject",
                      "hashtags": ""})
    conn = db.open_db(cfg.db_path)
    assert conn.execute("SELECT status FROM drafts WHERE id=?", (did,)
                        ).fetchone()["status"] == "REJECTED"
    assert conn.execute("SELECT COUNT(*) c FROM approvals WHERE revoked_at IS NULL"
                        ).fetchone()["c"] == 0


def test_signed_out_session_cannot_approve(panel):
    base, cfg, did = panel
    c, _ = login(base)
    c.req("/logout", {"csrf": _csrf(cfg, c.cookie)})
    code, _, _ = c.req("/decide", {"csrf": "whatever", "draft_id": did,
                                   "action": "approve", "hashtags": ""})
    assert code == 200  # redirected to the login page
    conn = db.open_db(cfg.db_path)
    assert conn.execute("SELECT COUNT(*) c FROM approvals").fetchone()["c"] == 0


# ------------- publish scope gates approval, not preview -------------
def _set_scope(cfg, scope, reason):
    conn = db.open_db(cfg.db_path)
    conn.execute("UPDATE assets SET publish_scope=?, publish_scope_reason=?",
                 (scope, reason))
    conn.execute("UPDATE drafts SET publish_blocked_reason=?",
                 (None if scope == "PUBLISHABLE" else f"asset publish scope is {scope}: {reason}",))
    conn.close()


def test_local_only_asset_can_be_previewed_but_not_approved(panel):
    base, cfg, did = panel
    _set_scope(cfg, "LOCAL_ONLY", "commercial republication scope not established")
    c, _ = login(base)

    # the preview and the texts are still fully available
    code, html_, _ = c.req(f"/draft/{did}")
    assert code == 200
    assert "Bu taslak için yayın kapalı" in html_
    assert f"/media/{did}" in html_
    req = urllib.request.Request(base + f"/media/{did}")
    req.add_header("Cookie", c.cookie)
    with urllib.request.urlopen(req) as resp:
        assert resp.status == 200 and len(resp.read()) > 1000

    # but approving it for a platform is refused
    code, html_, _ = c.req("/decide", {
        "csrf": _csrf(cfg, c.cookie), "draft_id": did, "action": "approve",
        "youtube_title": "t", "youtube_description": "d", "instagram_caption": "c",
        "hashtags": "", "t_youtube": "on"})
    assert code == 400
    assert "cannot be approved for a platform" in html_
    conn = db.open_db(cfg.db_path)
    assert conn.execute("SELECT COUNT(*) c FROM approvals").fetchone()["c"] == 0
    assert conn.execute(
        "SELECT COUNT(*) c FROM audit_log WHERE action='approve_refused_scope'"
    ).fetchone()["c"] == 1


def test_owner_edits_can_still_be_saved_on_a_blocked_draft(panel):
    base, cfg, did = panel
    _set_scope(cfg, "LOCAL_ONLY", "scope pending")
    c, _ = login(base)
    c.req("/decide", {"csrf": _csrf(cfg, c.cookie), "draft_id": did,
                      "action": "changes", "game": "Mobile Legends",
                      "character": "Miya", "youtube_title": "Mobile Legends Miya Gameplay",
                      "youtube_description": "x", "instagram_caption": "y",
                      "hashtags": "#MLBB"})
    conn = db.open_db(cfg.db_path)
    row = conn.execute("SELECT youtube_title, edited_by_owner FROM draft_metadata "
                       "WHERE draft_id=?", (did,)).fetchone()
    assert row["youtube_title"] == "Mobile Legends Miya Gameplay"
    assert row["edited_by_owner"] == 1


def test_technical_test_label_is_shown(panel):
    base, cfg, did = panel
    conn = db.open_db(cfg.db_path)
    conn.execute("UPDATE assets SET label='TECHNICAL TEST VIDEO'")
    conn.close()
    c, _ = login(base)
    code, html_, _ = c.req(f"/draft/{did}")
    assert "TECHNICAL TEST VIDEO" in html_ and "gerçek oyun görüntüsü DEĞİLDİR" in html_
    code, html_, _ = c.req("/")
    assert "TECHNICAL TEST VIDEO" in html_
