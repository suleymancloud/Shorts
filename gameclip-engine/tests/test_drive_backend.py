"""Google Drive backup, against a local stub server.

The guard that matters most is the quota check: this project must never be the
reason an account fills up and a paid upgrade starts to look necessary. So the
refusal is tested before the happy path.
"""
from __future__ import annotations

import http.server
import json
import threading

import pytest

from gce import storage
from gce.platforms import drive
from gce.platforms import http as gh


class Stub(http.server.BaseHTTPRequestHandler):
    routes: dict = {}
    seen: list = []

    def _handle(self):
        n = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(n) if n else b""
        Stub.seen.append({"m": self.command, "p": self.path, "body": body,
                          "headers": dict(self.headers)})
        h = Stub.routes.get((self.command, self.path.split("?")[0]))
        if h is None:
            self.send_response(404); self.end_headers(); self.wfile.write(b"{}"); return
        status, payload, extra = h(self, body)
        self.send_response(status)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(payload if isinstance(payload, bytes)
                         else json.dumps(payload).encode())

    do_GET = do_POST = do_PUT = _handle          # noqa: N815

    def log_message(self, *a):
        pass


@pytest.fixture()
def stub():
    Stub.routes, Stub.seen = {}, []
    srv = http.server.HTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", Stub
    srv.shutdown(); srv.server_close()


@pytest.fixture()
def client(stub, tmp_path, monkeypatch):
    base, S = stub
    monkeypatch.setattr(drive, "FILES", f"{base}/files")
    monkeypatch.setattr(drive, "UPLOAD", f"{base}/upload")
    monkeypatch.setattr(drive, "ABOUT", f"{base}/about")
    tok = tmp_path / "d.json"
    tok.write_text(json.dumps({"access_token": "live", "refresh_token": "r",
                               "client_id": "c", "client_secret": "s",
                               "expires_at": "2999-01-01T00:00:00Z"}))
    return drive.DriveClient(tok), base, S


def _quota(free_bytes, limit=15 * 10**9):
    return lambda h, b: (200, {"storageQuota": {"limit": str(limit),
                                                "usage": str(limit - free_bytes)},
                               "user": {"emailAddress": "x@example.com"}}, None)


def test_an_upload_that_would_not_fit_is_refused_before_it_starts(client, tmp_path):
    c, _base, S = client
    S.routes[("GET", "/about")] = _quota(free_bytes=10 * 10**6)      # 10 MB left
    f = tmp_path / "big.mp4"; f.write_bytes(b"0" * (50 * 10**6))     # 50 MB file

    with pytest.raises(drive.DriveFull) as e:
        c.upload(f, "folder1")
    assert "no paid upgrade" in str(e.value)
    assert not any(s["m"] == "PUT" for s in S.seen), "no bytes may be sent"


def test_headroom_is_kept_even_when_the_file_would_technically_fit(client, tmp_path):
    c, _base, S = client
    # 300 MB free, 100 MB file: it fits, but not with the 256 MB headroom.
    S.routes[("GET", "/about")] = _quota(free_bytes=300 * 10**6)
    f = tmp_path / "m.mp4"; f.write_bytes(b"0" * (100 * 10**6))
    with pytest.raises(drive.DriveFull):
        c.upload(f, "folder1")


def test_a_file_that_fits_is_uploaded_in_chunks(client, tmp_path, monkeypatch):
    c, base, S = client
    monkeypatch.setattr(drive, "CHUNK", 400)
    S.routes[("GET", "/about")] = _quota(free_bytes=5 * 10**9)
    S.routes[("POST", "/upload")] = lambda h, b: (
        200, {}, {"Location": f"{base}/session/1"})
    got = {"n": 0}

    def put(h, b):
        got["n"] += len(b)
        if got["n"] >= 1000:
            return 200, {"id": "drive-file-id"}, None
        return 308, {}, {"Range": f"bytes=0-{got['n'] - 1}"}

    S.routes[("PUT", "/session/1")] = put
    f = tmp_path / "v.mp4"; f.write_bytes(b"0" * 1000)

    assert c.upload(f, "fid") == "drive-file-id"
    assert len([s for s in S.seen if s["m"] == "PUT"]) == 3


def test_an_existing_folder_is_reused_not_duplicated(client):
    c, _base, S = client
    S.routes[("GET", "/files")] = lambda h, b: (
        200, {"files": [{"id": "existing", "name": "Approved"}]}, None)
    assert c.ensure_folder("Approved") == "existing"
    assert not any(s["m"] == "POST" for s in S.seen), "it must not create a second one"


def test_unlimited_storage_is_not_treated_as_zero(client, tmp_path):
    c, _base, S = client
    S.routes[("GET", "/about")] = lambda h, b: (
        200, {"storageQuota": {"usage": "1"}, "user": {}}, None)   # no limit key
    c.check_room_for(10 ** 12)                                     # must not raise


# ------------------------------------------------------------ the backend
def test_the_backend_marks_its_handles_so_they_cannot_be_confused(client, tmp_path,
                                                                  monkeypatch):
    c, base, S = client
    S.routes[("GET", "/about")] = _quota(free_bytes=5 * 10**9)
    S.routes[("GET", "/files")] = lambda h, b: (200, {"files": [{"id": "f1"}]}, None)
    S.routes[("POST", "/upload")] = lambda h, b: (
        200, {}, {"Location": f"{base}/session/2"})
    S.routes[("PUT", "/session/2")] = lambda h, b: (200, {"id": "abc123"}, None)

    be = storage.DriveBackend(c.token_path)
    monkeypatch.setattr(be, "client", c)
    f = tmp_path / "v.mp4"; f.write_bytes(b"0" * 10)
    assert be.put(f, "Approved") == "drive:abc123"


def test_a_missing_drive_token_reads_as_not_connected(tmp_path):
    be = storage.DriveBackend(tmp_path / "missing.json")
    f = tmp_path / "v.mp4"; f.write_bytes(b"0")
    with pytest.raises(storage.StorageUnavailable) as e:
        be.put(f, "Approved")
    assert "drive-connect" in str(e.value)


def test_a_local_handle_is_rejected_by_the_drive_backend(tmp_path):
    be = storage.DriveBackend(tmp_path / "t.json")
    with pytest.raises(storage.StorageUnavailable):
        be.get("/var/renders/final.mp4", tmp_path / "out.mp4")
