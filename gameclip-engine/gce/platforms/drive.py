"""Google Drive, on the free capacity the account already has.

Two things make this safe to leave running:

  * before every upload it asks Drive how much room is left and refuses if the
    file would not fit, so it can never be the reason an account fills up and
    a paid upgrade starts looking necessary;
  * it uses the `drive.file` scope, which only ever sees files this app itself
    created. It cannot read the rest of the user's Drive.

Resumable upload, same reasoning as YouTube: a render is tens of megabytes and
a dropped connection should not mean starting over.
"""
from __future__ import annotations

import json
import mimetypes
from pathlib import Path

from . import http, oauth

FILES = "https://www.googleapis.com/drive/v3/files"
UPLOAD = "https://www.googleapis.com/upload/drive/v3/files?uploadType=resumable"
ABOUT = "https://www.googleapis.com/drive/v3/about?fields=storageQuota,user"
CHUNK = 8 * 1024 * 1024
# Never fill the last of the account's room; leave a visible margin.
HEADROOM_BYTES = 256 * 1024 * 1024


class DriveFull(RuntimeError):
    pass


class DriveClient:
    def __init__(self, token_path: Path, root_folder_id: str = ""):
        self.token_path = Path(token_path)
        self.root_folder_id = root_folder_id

    def _auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {oauth.access_token(self.token_path)}"}

    # ------------------------------------------------------------- quota
    def quota(self) -> dict:
        body = http.get_json(ABOUT, self._auth())
        q = (body or {}).get("storageQuota", {})
        limit = int(q["limit"]) if q.get("limit") else None      # None = unlimited
        usage = int(q.get("usage", 0))
        return {"limit": limit, "usage": usage,
                "free": None if limit is None else max(0, limit - usage),
                "user": (body or {}).get("user", {}).get("emailAddress", "")}

    def check_room_for(self, size: int) -> None:
        q = self.quota()
        if q["free"] is None:
            return
        if size + HEADROOM_BYTES > q["free"]:
            raise DriveFull(
                f"refusing to upload {size / 1e6:.0f} MB: only {q['free'] / 1e6:.0f} MB "
                f"free on this Drive and {HEADROOM_BYTES / 1e6:.0f} MB is kept as "
                f"headroom. Free some space; no paid upgrade is taken.")

    # ------------------------------------------------------------ folders
    def ensure_folder(self, name: str, parent: str = "") -> str:
        parent = parent or self.root_folder_id
        safe = name.replace("'", "\\'")
        q = (f"name='{safe}' and mimeType='application/vnd.google-apps.folder' "
             f"and trashed=false")
        if parent:
            q += f" and '{parent}' in parents"
        body = http.get_json(
            f"{FILES}?q={http.urllib.parse.quote(q)}&fields=files(id,name)", self._auth())
        files = (body or {}).get("files") or []
        if files:
            return files[0]["id"]
        meta = {"name": name, "mimeType": "application/vnd.google-apps.folder"}
        if parent:
            meta["parents"] = [parent]
        created = http.post_json(FILES, meta, self._auth())
        return created["id"]

    # ------------------------------------------------------------- upload
    def upload(self, local_path: Path, folder_id: str, name: str = "") -> str:
        path = Path(local_path)
        if not path.is_file():
            raise http.PermanentError(f"no such file: {path}")
        size = path.stat().st_size
        self.check_room_for(size)

        meta = {"name": name or path.name}
        if folder_id:
            meta["parents"] = [folder_id]
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        _st, _b, headers = http.request(
            "POST", UPLOAD,
            headers={**self._auth(), "Content-Type": "application/json",
                     "X-Upload-Content-Type": ctype,
                     "X-Upload-Content-Length": str(size)},
            data=json.dumps(meta).encode("utf-8"))
        session = headers.get("Location") or headers.get("location")
        if not session:
            raise http.TransientError("Drive returned no resumable upload URI")

        sent = 0
        with path.open("rb") as fh:
            while sent < size:
                chunk = fh.read(CHUNK)
                if not chunk:
                    break
                last = sent + len(chunk) - 1
                status, body, _h = http.request(
                    "PUT", session,
                    headers={"Content-Length": str(len(chunk)),
                             "Content-Range": f"bytes {sent}-{last}/{size}"},
                    data=chunk, timeout=600)
                sent += len(chunk)
                if status in (200, 201):
                    return body["id"] if isinstance(body, dict) else ""
                if status != 308:
                    raise http.TransientError(f"unexpected {status} during the upload")
        raise http.TransientError("the upload finished but Drive returned no file id")

    def download(self, file_id: str, dest: Path) -> Path:
        status, body, _h = http.request(
            "GET", f"{FILES}/{file_id}?alt=media", headers=self._auth(),
            expect_json=False, timeout=600)
        if status != 200:
            raise http.TransientError(f"Drive returned {status} for {file_id}")
        Path(dest).parent.mkdir(parents=True, exist_ok=True)
        Path(dest).write_bytes(body.encode("utf-8", "surrogateescape")
                               if isinstance(body, str) else body)
        return Path(dest)
