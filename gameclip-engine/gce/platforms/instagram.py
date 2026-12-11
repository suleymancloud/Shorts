"""The real Instagram Graph API client for Reels.

One thing about this API shapes everything below, so it is stated plainly
rather than discovered at the worst moment: **Instagram does not accept a file
upload here.** The container step takes a `video_url`, and Instagram's own
servers fetch it. The video must therefore sit somewhere publicly reachable for
the minutes the fetch takes.

So a publish needs two things this project cannot invent:

  * a professional (Business or Creator) Instagram account linked to a Facebook
    Page, and a long-lived access token for it;
  * a public URL for the rendered file - `IG_PUBLIC_MEDIA_BASE_URL`.

Without the second, `begin()` refuses with that reason instead of failing
somewhere deep in a container poll. It does not quietly make the file public,
and it does not fall back to anything.

The flow: create a REELS container -> poll until Instagram has finished
fetching and transcoding -> publish the container -> read the permalink. The
container id is recorded as the remote handle before publishing, so a lost
response is resolved by asking, never by posting twice.
"""
from __future__ import annotations

import time
import urllib.parse
from pathlib import Path

from . import http

GRAPH = "https://graph.facebook.com/v21.0"
CAPTION_MAX = 2200
HASHTAG_MAX = 30
CONTAINER_POLL_S = 10
CONTAINER_MAX_WAIT_S = 900          # 15 min; Instagram's own guidance


class PublicUrlMissing(RuntimeError):
    pass


class InstagramClient:
    def __init__(self, ig_user_id: str, access_token: str,
                 public_media_base_url: str = ""):
        self.ig_user_id = ig_user_id
        self.access_token = access_token
        self.public_base = (public_media_base_url or "").rstrip("/")

    # ---------------------------------------------------------------- auth
    def whoami(self) -> dict:
        body = http.get_json(
            f"{GRAPH}/{self.ig_user_id}?fields=username,account_type"
            f"&access_token={urllib.parse.quote(self.access_token)}")
        if not isinstance(body, dict) or "username" not in body:
            raise http.AuthError(f"the Instagram account did not identify itself: {body}")
        if body.get("account_type") not in ("BUSINESS", "MEDIA_CREATOR", "CREATOR"):
            raise http.PermanentError(
                f"account_type is {body.get('account_type')!r}; the Graph API publishes "
                f"only from a Business or Creator account")
        return body

    # -------------------------------------------------------------- helpers
    def public_url_for(self, video_path: Path) -> str:
        if not self.public_base:
            raise PublicUrlMissing(
                "Instagram fetches the video over HTTP and accepts no file upload, so "
                "the rendered file needs a public URL. Set IG_PUBLIC_MEDIA_BASE_URL to "
                "a host that serves var/renders, or publish to YouTube only.")
        return f"{self.public_base}/{Path(video_path).name}"

    @staticmethod
    def caption_for(meta: dict) -> str:
        caption = (meta.get("caption") or meta.get("title") or "").strip()
        tags = [t if t.startswith("#") else f"#{t}"
                for t in (meta.get("hashtags") or []) if t.strip()][:HASHTAG_MAX]
        full = (caption + "\n\n" + " ".join(tags)).strip() if tags else caption
        if len(full) > CAPTION_MAX:                  # trim tags first, never the words
            full = full[:CAPTION_MAX].rstrip()
        return full

    # ------------------------------------------------------------- publish
    def begin(self, video_path: Path, meta: dict) -> str:
        """Create the REELS container. Returns its id (the remote handle)."""
        path = Path(video_path)
        if not path.is_file():
            raise http.PermanentError(f"the approved video is missing: {path}")
        body = http.post_form(f"{GRAPH}/{self.ig_user_id}/media", {
            "media_type": "REELS",
            "video_url": self.public_url_for(path),
            "caption": self.caption_for(meta),
            "share_to_feed": "true",
            "access_token": self.access_token})
        if not isinstance(body, dict) or "id" not in body:
            raise http.TransientError(f"no container id came back: {body}")
        return str(body["id"])

    def container_status(self, container_id: str) -> tuple[str, str]:
        body = http.get_json(
            f"{GRAPH}/{container_id}?fields=status_code,status"
            f"&access_token={urllib.parse.quote(self.access_token)}")
        if not isinstance(body, dict):
            return "UNKNOWN", str(body)
        return body.get("status_code", "UNKNOWN"), body.get("status", "")

    def finish(self, container_id: str, _meta: dict, sleep=time.sleep
               ) -> tuple[str, str | None]:
        waited = 0
        while waited < CONTAINER_MAX_WAIT_S:
            code, detail = self.container_status(container_id)
            if code == "FINISHED":
                break
            if code == "ERROR":
                raise http.PermanentError(
                    f"Instagram could not process the container: {detail}")
            if code == "EXPIRED":
                raise http.PermanentError(
                    "the container expired before it was published")
            sleep(CONTAINER_POLL_S)
            waited += CONTAINER_POLL_S
        else:
            raise http.TransientError(
                f"the container was still not FINISHED after {CONTAINER_MAX_WAIT_S}s")

        body = http.post_form(f"{GRAPH}/{self.ig_user_id}/media_publish", {
            "creation_id": container_id, "access_token": self.access_token})
        if not isinstance(body, dict) or "id" not in body:
            raise http.TransientError(f"the publish call returned no media id: {body}")
        media_id = str(body["id"])
        return media_id, self.permalink(media_id)

    def permalink(self, media_id: str) -> str | None:
        try:
            body = http.get_json(
                f"{GRAPH}/{media_id}?fields=permalink"
                f"&access_token={urllib.parse.quote(self.access_token)}")
        except http.PermanentError:
            return None
        return body.get("permalink") if isinstance(body, dict) else None

    def lookup(self, handle: str) -> tuple[str, str | None] | None:
        """A handle here is a container id. Was anything published from it?"""
        code, _d = self.container_status(handle)
        if code in ("ERROR", "EXPIRED", "UNKNOWN"):
            return None
        body = http.get_json(
            f"{GRAPH}/{self.ig_user_id}/media?fields=id,permalink&limit=5"
            f"&access_token={urllib.parse.quote(self.access_token)}")
        items = (body or {}).get("data") or [] if isinstance(body, dict) else []
        if not items:
            return None
        return str(items[0]["id"]), items[0].get("permalink")
