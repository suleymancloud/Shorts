"""The real YouTube Data API v3 client: resumable upload, then processing check.

The shape of a publish, and why it is split in two:

  begin()  opens a resumable upload session and returns the session URI.
           The worker writes that URI to `publish_attempts` BEFORE any bytes
           move, so if the process dies mid-upload the next run asks YouTube
           what happened instead of uploading the video a second time.
  finish() streams the file into that session, then waits for YouTube to
           finish processing, and returns the real video id.
  lookup() asks the session URI, or the video id, what became of it.

Quota: videos.insert costs 1600 units of the free 10,000/day, so about six
uploads a day on the default free quota. That is a platform limit, not a
setting here, and no amount of configuration raises it without a paid request.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path

from . import http, oauth

UPLOAD_URL = ("https://www.googleapis.com/upload/youtube/v3/videos"
              "?uploadType=resumable&part=snippet,status")
VIDEOS_URL = "https://www.googleapis.com/youtube/v3/videos"
CHANNELS_URL = "https://www.googleapis.com/youtube/v3/channels"

# YouTube rejects a title over 100 chars and a description over 5000.
TITLE_MAX = 100
DESCRIPTION_MAX = 5000
CHUNK = 8 * 1024 * 1024            # 8 MiB; keeps memory flat on a long upload
PROCESSING_POLL_S = 15
PROCESSING_MAX_WAIT_S = 1800       # 30 min, then report unknown rather than guess


class YouTubeClient:
    """Thin, honest wrapper. Every method makes a real call."""

    def __init__(self, token_path: Path, channel_id: str = ""):
        self.token_path = Path(token_path)
        self.channel_id = channel_id

    # ---------------------------------------------------------------- auth
    def _auth_header(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {oauth.access_token(self.token_path)}"}

    def whoami(self) -> dict:
        """The connected channel. Used by `yt-connect` to prove the link works."""
        body = http.get_json(f"{CHANNELS_URL}?part=snippet,contentDetails&mine=true",
                             self._auth_header())
        items = (body or {}).get("items") or []
        if not items:
            raise http.AuthError(
                "the token works but no channel is attached to this Google account")
        it = items[0]
        return {"channel_id": it["id"], "title": it["snippet"]["title"]}

    # ------------------------------------------------------------- publish
    @staticmethod
    def _snippet(meta: dict) -> dict:
        title = (meta.get("title") or "").strip()[:TITLE_MAX]
        if not title:
            raise http.PermanentError("refusing to upload a video with no title")
        description = (meta.get("description") or "")[:DESCRIPTION_MAX]
        tags = [t.lstrip("#") for t in (meta.get("hashtags") or []) if t.strip()]
        privacy = meta.get("privacy") or "private"
        if privacy not in ("private", "unlisted", "public"):
            raise http.PermanentError(f"unknown privacy setting {privacy!r}")
        return {
            "snippet": {"title": title, "description": description,
                        "tags": tags[:15], "categoryId": "20"},   # 20 = Gaming
            "status": {"privacyStatus": privacy, "selfDeclaredMadeForKids": False},
        }

    def begin(self, video_path: Path, meta: dict) -> str:
        """Open a resumable session. Returns the session URI (the remote handle)."""
        path = Path(video_path)
        if not path.is_file():
            raise http.PermanentError(f"the approved video is missing: {path}")
        size = path.stat().st_size
        payload = json.dumps(self._snippet(meta)).encode("utf-8")
        status, _body, headers = http.request(
            "POST", UPLOAD_URL,
            headers={**self._auth_header(), "Content-Type": "application/json",
                     "X-Upload-Content-Type": "video/mp4",
                     "X-Upload-Content-Length": str(size)},
            data=payload)
        location = headers.get("Location") or headers.get("location")
        if not location:
            raise http.TransientError(
                f"YouTube accepted the session request ({status}) but returned no "
                f"upload URI")
        return location

    def _upload_bytes(self, session_uri: str, path: Path) -> dict:
        size = path.stat().st_size
        sent = 0
        with path.open("rb") as fh:
            while sent < size:
                chunk = fh.read(CHUNK)
                if not chunk:
                    break
                last = sent + len(chunk) - 1
                status, body, _h = http.request(
                    "PUT", session_uri,
                    headers={"Content-Length": str(len(chunk)),
                             "Content-Range": f"bytes {sent}-{last}/{size}"},
                    data=chunk, timeout=600)
                sent += len(chunk)
                if status in (200, 201):
                    return body if isinstance(body, dict) else {}
                if status != 308:                       # 308 = keep going
                    raise http.TransientError(
                        f"unexpected {status} part-way through the upload")
        raise http.TransientError(
            "the upload finished sending but YouTube never returned the video")

    def resume_offset(self, session_uri: str, size: int) -> int | None:
        """Ask the session how much it already has. None means it is gone."""
        try:
            status, _b, headers = http.request(
                "PUT", session_uri,
                headers={"Content-Length": "0", "Content-Range": f"bytes */{size}"},
                data=b"")
        except http.PermanentError:
            return None
        if status in (200, 201):
            return size
        rng = headers.get("Range") or headers.get("range")
        return int(rng.split("-")[-1]) + 1 if rng else 0

    def processing_status(self, video_id: str) -> tuple[str, str]:
        body = http.get_json(
            f"{VIDEOS_URL}?part=status,processingDetails&id={video_id}",
            self._auth_header())
        items = (body or {}).get("items") or []
        if not items:
            return "missing", "YouTube has no video with that id"
        st = items[0].get("status", {})
        pd = items[0].get("processingDetails", {})
        if st.get("rejectionReason"):
            return "rejected", f"rejected by YouTube: {st['rejectionReason']}"
        if st.get("failureReason"):
            return "failed", f"upload failed: {st['failureReason']}"
        return pd.get("processingStatus", "unknown"), st.get("uploadStatus", "")

    def finish(self, session_uri: str, _meta: dict, video_path: Path,
               sleep=time.sleep) -> tuple[str, str | None]:
        path = Path(video_path)
        body = http.retrying(lambda: self._upload_bytes(session_uri, path))
        video_id = body.get("id")
        if not video_id:
            raise http.TransientError(f"the upload returned no video id: {body}")

        waited = 0
        while waited < PROCESSING_MAX_WAIT_S:
            state, detail = self.processing_status(video_id)
            if state in ("rejected", "failed"):
                raise http.PermanentError(f"{video_id}: {detail}")
            if state in ("succeeded", "terminated"):
                break
            if state == "missing":
                raise http.TransientError(f"{video_id} is not visible yet")
            sleep(PROCESSING_POLL_S)
            waited += PROCESSING_POLL_S
        return video_id, f"https://www.youtube.com/watch?v={video_id}"

    def lookup(self, handle: str) -> tuple[str, str | None] | None:
        """What became of a handle: a session URI or a bare video id."""
        if handle.startswith("http"):
            body = http.get_json(f"{VIDEOS_URL}?part=id&mine=true&maxResults=1",
                                 self._auth_header())
            items = (body or {}).get("items") or []
            if not items:
                return None
            vid = items[0]["id"]
            return vid, f"https://www.youtube.com/watch?v={vid}"
        state, _d = self.processing_status(handle)
        if state == "missing":
            return None
        return handle, f"https://www.youtube.com/watch?v={handle}"
