"""Integration tests for the YouTube and Instagram clients.

These run against a LOCAL STUB SERVER, not against Google or Meta. That is a
deliberate and stated limit: no account is connected in this environment, so
nothing here proves the real platforms behave as modelled. What it does prove
is the part that is ours - that the client speaks the documented protocol,
chunks a resumable upload correctly, records a handle before publishing,
waits for processing, and turns each HTTP status into the right decision.

Anything these tests pass is "the client is correct against the documented
API", never "the integration is verified live".
"""
from __future__ import annotations

import http.server
import json
import threading
from pathlib import Path

import pytest

from gce.platforms import http as gh
from gce.platforms import instagram as ig
from gce.platforms import oauth
from gce.platforms import youtube as yt


class Stub(http.server.BaseHTTPRequestHandler):
    routes: dict = {}
    seen: list = []

    def _handle(self):
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        key = (self.command, self.path.split("?")[0])
        Stub.seen.append({"method": self.command, "path": self.path,
                          "headers": dict(self.headers), "body": body})
        handler = Stub.routes.get(key)
        if handler is None:
            self.send_response(404); self.end_headers(); self.wfile.write(b"{}")
            return
        status, payload, extra = handler(self, body)
        self.send_response(status)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps(payload).encode() if not isinstance(payload, bytes)
                         else payload)

    do_GET = do_POST = do_PUT = _handle           # noqa: N815

    def log_message(self, *a):
        pass


@pytest.fixture()
def stub():
    Stub.routes, Stub.seen = {}, []
    srv = http.server.HTTPServer(("127.0.0.1", 0), Stub)
    t = threading.Thread(target=srv.serve_forever, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{srv.server_port}"
    yield base, Stub
    srv.shutdown(); srv.server_close()


# ------------------------------------------------------------------- http
def test_a_401_is_an_auth_error_and_is_never_retried(stub):
    base, S = stub
    S.routes[("GET", "/x")] = lambda h, b: (401, {"error": "nope"}, None)
    calls = []
    with pytest.raises(gh.AuthError):
        gh.retrying(lambda: (calls.append(1), gh.get_json(f"{base}/x"))[1], attempts=3)
    assert len(calls) == 1, "an auth failure must not be retried"


def test_a_500_is_transient_and_is_retried(stub):
    base, S = stub
    S.routes[("GET", "/x")] = lambda h, b: (503, {"error": "later"}, None)
    calls = []
    with pytest.raises(gh.TransientError):
        gh.retrying(lambda: (calls.append(1), gh.get_json(f"{base}/x"))[1],
                    attempts=3, sleep=lambda s: None)
    assert len(calls) == 3


def test_a_400_is_permanent(stub):
    base, S = stub
    S.routes[("GET", "/x")] = lambda h, b: (400, {"error": "bad"}, None)
    with pytest.raises(gh.PermanentError):
        gh.get_json(f"{base}/x")


# ----------------------------------------------------------------- oauth
def test_an_expired_token_is_refreshed_and_written_back(stub, tmp_path, monkeypatch):
    base, S = stub
    S.routes[("POST", "/token")] = lambda h, b: (
        200, {"access_token": "fresh-abc", "expires_in": 3600}, None)
    monkeypatch.setattr(oauth, "TOKEN_ENDPOINT", f"{base}/token")

    path = tmp_path / "tok.json"
    path.write_text(json.dumps({
        "access_token": "stale", "refresh_token": "r1", "client_id": "cid",
        "client_secret": "sec", "expires_at": "2000-01-01T00:00:00Z"}))

    assert oauth.access_token(path) == "fresh-abc"
    # written back, so the next process does not refresh again
    assert json.loads(path.read_text())["access_token"] == "fresh-abc"
    assert json.loads(path.read_text())["refresh_token"] == "r1"


def test_a_missing_token_file_says_the_account_is_not_connected(tmp_path):
    with pytest.raises(oauth.OAuthNotConfigured) as e:
        oauth.load(tmp_path / "nothing.json")
    assert "yt-connect" in str(e.value)


# --------------------------------------------------------------- youtube
def _yt_client(base, tmp_path, monkeypatch):
    monkeypatch.setattr(yt, "UPLOAD_URL", f"{base}/upload")
    monkeypatch.setattr(yt, "VIDEOS_URL", f"{base}/videos")
    monkeypatch.setattr(yt, "CHANNELS_URL", f"{base}/channels")
    tok = tmp_path / "tok.json"
    tok.write_text(json.dumps({
        "access_token": "live", "refresh_token": "r", "client_id": "c",
        "client_secret": "s", "expires_at": "2999-01-01T00:00:00Z"}))
    return yt.YouTubeClient(tok)


def test_begin_opens_a_resumable_session_and_returns_its_uri(stub, tmp_path, monkeypatch):
    base, S = stub
    S.routes[("POST", "/upload")] = lambda h, b: (
        200, {}, {"Location": f"{base}/session/42"})
    c = _yt_client(base, tmp_path, monkeypatch)
    video = tmp_path / "v.mp4"; video.write_bytes(b"x" * 1000)

    uri = c.begin(video, {"title": "Mobile Legends Miya Gameplay", "privacy": "private"})
    assert uri.endswith("/session/42")
    sent = json.loads(S.seen[-1]["body"])
    assert sent["snippet"]["title"] == "Mobile Legends Miya Gameplay"
    assert sent["status"]["privacyStatus"] == "private"
    assert sent["snippet"]["categoryId"] == "20"
    assert S.seen[-1]["headers"]["X-Upload-Content-Length"] == "1000"
    assert S.seen[-1]["headers"]["Authorization"] == "Bearer live"


def test_an_untitled_video_is_refused_before_any_call(stub, tmp_path, monkeypatch):
    base, S = stub
    c = _yt_client(base, tmp_path, monkeypatch)
    video = tmp_path / "v.mp4"; video.write_bytes(b"x")
    with pytest.raises(gh.PermanentError):
        c.begin(video, {"title": "   "})
    assert S.seen == []


def test_the_upload_is_chunked_and_ends_with_a_real_video_id(stub, tmp_path, monkeypatch):
    base, S = stub
    monkeypatch.setattr(yt, "CHUNK", 400)
    size = 1000
    state = {"got": 0}

    def put(h, b):
        state["got"] += len(b)
        if state["got"] >= size:
            return 200, {"id": "dQw4w9WgXcQ"}, None
        return 308, {}, {"Range": f"bytes=0-{state['got'] - 1}"}

    S.routes[("PUT", "/session/42")] = put
    S.routes[("GET", "/videos")] = lambda h, b: (
        200, {"items": [{"status": {"uploadStatus": "processed"},
                         "processingDetails": {"processingStatus": "succeeded"}}]}, None)
    c = _yt_client(base, tmp_path, monkeypatch)
    video = tmp_path / "v.mp4"; video.write_bytes(b"x" * size)

    vid, link = c.finish(f"{base}/session/42", {}, video, sleep=lambda s: None)
    assert vid == "dQw4w9WgXcQ"
    assert link == "https://www.youtube.com/watch?v=dQw4w9WgXcQ"
    puts = [s for s in S.seen if s["method"] == "PUT"]
    assert len(puts) == 3, "1000 bytes in 400-byte chunks is three requests"
    assert puts[0]["headers"]["Content-Range"] == "bytes 0-399/1000"
    assert puts[-1]["headers"]["Content-Range"] == "bytes 800-999/1000"


def test_a_video_rejected_by_youtube_is_permanent_not_retried(stub, tmp_path, monkeypatch):
    base, S = stub
    S.routes[("PUT", "/session/9")] = lambda h, b: (200, {"id": "vid123abcd"}, None)
    S.routes[("GET", "/videos")] = lambda h, b: (
        200, {"items": [{"status": {"rejectionReason": "copyright"},
                         "processingDetails": {}}]}, None)
    c = _yt_client(base, tmp_path, monkeypatch)
    video = tmp_path / "v.mp4"; video.write_bytes(b"x" * 10)
    with pytest.raises(gh.PermanentError) as e:
        c.finish(f"{base}/session/9", {}, video, sleep=lambda s: None)
    assert "copyright" in str(e.value)


def test_resume_offset_reports_how_much_youtube_already_has(stub, tmp_path, monkeypatch):
    base, S = stub
    S.routes[("PUT", "/session/7")] = lambda h, b: (
        308, {}, {"Range": "bytes=0-511"})
    c = _yt_client(base, tmp_path, monkeypatch)
    assert c.resume_offset(f"{base}/session/7", 1000) == 512


def test_whoami_names_the_connected_channel(stub, tmp_path, monkeypatch):
    base, S = stub
    S.routes[("GET", "/channels")] = lambda h, b: (
        200, {"items": [{"id": "UC123", "snippet": {"title": "Kanal"}}]}, None)
    c = _yt_client(base, tmp_path, monkeypatch)
    assert c.whoami() == {"channel_id": "UC123", "title": "Kanal"}


# ------------------------------------------------------------- instagram
def test_instagram_refuses_without_a_public_url_before_any_call(tmp_path):
    c = ig.InstagramClient("17841400000000000", "tok", public_media_base_url="",
                           upload_mode="public_url")
    video = tmp_path / "v.mp4"; video.write_bytes(b"x")
    with pytest.raises(ig.PublicUrlMissing) as e:
        c.begin(video, {"caption": "x"})
    msg = str(e.value)
    assert "public-URL upload mode" in msg
    assert "IG_UPLOAD_MODE=resumable" in msg, (
        "the message must point at the direct-upload mode, not claim a "
        "public URL is always mandatory"
    )


def test_the_container_flow_ends_in_a_media_id_and_permalink(stub, tmp_path, monkeypatch):
    base, S = stub
    monkeypatch.setattr(ig, "GRAPH", base)
    polls = {"n": 0}

    def status(h, b):
        polls["n"] += 1
        return 200, {"status_code": "FINISHED" if polls["n"] > 1 else "IN_PROGRESS"}, None

    S.routes[("POST", "/17841400000000000/media")] = lambda h, b: (
        200, {"id": "container-1"}, None)
    S.routes[("GET", "/container-1")] = status
    S.routes[("POST", "/17841400000000000/media_publish")] = lambda h, b: (
        200, {"id": "17895695668004550"}, None)
    S.routes[("GET", "/17895695668004550")] = lambda h, b: (
        200, {"permalink": "https://www.instagram.com/reel/abc/"}, None)

    c = ig.InstagramClient("17841400000000000", "tok",
                           public_media_base_url="https://media.example.net/r",
                           upload_mode="public_url")
    video = tmp_path / "v.mp4"; video.write_bytes(b"x")

    handle = c.begin(video, {"caption": "Mobile Legends Miya Gameplay",
                             "hashtags": ["#MLBB"]})
    assert handle == "container-1"
    media_id, link = c.finish(handle, {}, sleep=lambda s: None)
    assert media_id == "17895695668004550"
    assert link == "https://www.instagram.com/reel/abc/"
    assert polls["n"] == 2, "it waits for the container instead of publishing early"


def test_a_container_error_is_permanent(stub, tmp_path, monkeypatch):
    base, S = stub
    monkeypatch.setattr(ig, "GRAPH", base)
    S.routes[("GET", "/c9")] = lambda h, b: (
        200, {"status_code": "ERROR", "status": "video format"}, None)
    c = ig.InstagramClient("1", "tok", public_media_base_url="https://x/y")
    with pytest.raises(gh.PermanentError) as e:
        c.finish("c9", {}, sleep=lambda s: None)
    assert "video format" in str(e.value)


def test_a_personal_account_is_refused(stub, monkeypatch):
    base, S = stub
    monkeypatch.setattr(ig, "GRAPH", base)
    S.routes[("GET", "/1")] = lambda h, b: (
        200, {"username": "x", "account_type": "PERSONAL"}, None)
    c = ig.InstagramClient("1", "tok")
    with pytest.raises(gh.PermanentError) as e:
        c.whoami()
    assert "Business or Creator" in str(e.value)


def test_the_caption_carries_the_hashtags_and_is_capped():
    c = ig.InstagramClient("1", "t")
    out = c.caption_for({"caption": "Mobile Legends Miya Penta Kill",
                         "hashtags": ["#MLBB", "Miya"]})
    assert out.startswith("Mobile Legends Miya Penta Kill")
    assert "#MLBB" in out and "#Miya" in out
    long = c.caption_for({"caption": "x" * 3000, "hashtags": ["#a"]})
    assert len(long) <= ig.CAPTION_MAX


# ------------------------------------------------- instagram upload modes
# WHAT THESE PROVE AND WHAT THEY DO NOT.
# The stub below was built from the same unverified understanding of Meta's
# resumable upload as the client itself (developers.facebook.com is refused by
# this session's network, so the documentation could not be read). So these
# tests prove the client is internally consistent - it sends the parameters it
# means to, uploads the bytes, fails loudly on an unexpected answer. They do
# NOT prove Meta accepts any of it. The public-URL mode is the long-standing
# path and is unaffected.

def _ig_client(base, monkeypatch, **kw):
    monkeypatch.setattr(ig, "GRAPH", base)
    monkeypatch.setattr(ig, "RUPLOAD", f"{base}/rupload")
    return ig.InstagramClient("17841400000000000", "tok", **kw)


def test_a_local_file_is_uploaded_without_any_public_url(stub, tmp_path, monkeypatch):
    """The correction that matters: no hosting, no CDN, no public URL."""
    base, S = stub
    S.routes[("POST", "/17841400000000000/media")] = lambda h, b: (
        200, {"id": "container-9", "uri": f"{base}/rupload/container-9"}, None)
    S.routes[("POST", "/rupload/container-9")] = lambda h, b: (
        200, {"success": True}, None)

    c = _ig_client(base, monkeypatch, upload_mode="resumable")   # no public base
    video = tmp_path / "v.mp4"; video.write_bytes(b"VIDEOBYTES" * 10)

    assert c.begin(video, {"caption": "Mobile Legends Miya Penta Kill"}) == "container-9"

    create = next(s for s in S.seen if s["path"].endswith("/media"))
    assert b"upload_type=resumable" in create["body"]
    assert b"media_type=REELS" in create["body"]
    assert b"video_url" not in create["body"], "no URL may be sent in this mode"

    put = next(s for s in S.seen if "/rupload/" in s["path"])
    assert put["body"] == b"VIDEOBYTES" * 10, "the real bytes must be sent"
    # urllib capitalises header names on the way out; HTTP treats them as
    # case-insensitive, so compare that way rather than pinning the casing.
    h = {k.lower(): v for k, v in put["headers"].items()}
    assert h["authorization"] == "OAuth tok"
    assert h["offset"] == "0"
    assert h["file_size"] == str(len(b"VIDEOBYTES" * 10))


def test_an_unconfirmed_resumable_upload_raises_instead_of_looking_successful(
        stub, tmp_path, monkeypatch):
    base, S = stub
    S.routes[("POST", "/17841400000000000/media")] = lambda h, b: (
        200, {"id": "c1", "uri": f"{base}/rupload/c1"}, None)
    # 200, but nothing that confirms the bytes landed.
    S.routes[("POST", "/rupload/c1")] = lambda h, b: (200, {"note": "hmm"}, None)

    c = _ig_client(base, monkeypatch, upload_mode="resumable")
    video = tmp_path / "v.mp4"; video.write_bytes(b"x")
    with pytest.raises(gh.TransientError) as e:
        c.begin(video, {"caption": "x"})
    assert "did not confirm" in str(e.value)


def test_auto_falls_back_to_the_url_mode_only_when_one_is_configured(
        stub, tmp_path, monkeypatch):
    base, S = stub
    calls = {"n": 0}

    def create(h, b):
        calls["n"] += 1
        if b"upload_type=resumable" in b:
            return 400, {"error": "resumable not available for this account"}, None
        return 200, {"id": "url-container"}, None

    S.routes[("POST", "/17841400000000000/media")] = create
    video = tmp_path / "v.mp4"; video.write_bytes(b"x")

    # with a public base: it falls back, and records why
    c = _ig_client(base, monkeypatch, upload_mode="auto",
                   public_media_base_url="https://media.example.net/r")
    assert c.begin(video, {"caption": "x"}) == "url-container"
    assert c.last_fallback_reason and "resumable" in c.last_fallback_reason

    # without one: it raises rather than inventing somewhere to host the file
    c2 = _ig_client(base, monkeypatch, upload_mode="auto")
    with pytest.raises(gh.PermanentError):
        c2.begin(video, {"caption": "x"})


def test_the_public_url_mode_says_what_is_missing_and_names_the_alternative(tmp_path):
    c = ig.InstagramClient("1", "t", upload_mode="public_url")
    video = tmp_path / "v.mp4"; video.write_bytes(b"x")
    with pytest.raises(ig.PublicUrlMissing) as e:
        c.begin(video, {"caption": "x"})
    assert "IG_UPLOAD_MODE=resumable" in str(e.value)


def test_the_login_type_picks_the_graph_host():
    assert ig.InstagramClient("1", "t", login_type="facebook").graph \
        == ig.GRAPH_FACEBOOK
    assert ig.InstagramClient("1", "t", login_type="instagram").graph \
        == ig.GRAPH_INSTAGRAM


def test_an_unknown_upload_mode_is_refused_at_construction():
    with pytest.raises(ValueError):
        ig.InstagramClient("1", "t", upload_mode="whatever")
