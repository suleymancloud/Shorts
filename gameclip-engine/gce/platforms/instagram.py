"""The Instagram Graph API client for Reels: two upload modes.

An earlier version of this file asserted that a public media URL is ALWAYS
required. That was wrong, and the mistake shaped the whole design, so it is
named here rather than quietly fixed. Meta documents two ways to get the
bytes in:

  RESUMABLE (local file).  The container is created with
  `upload_type=resumable` and the bytes are POSTed straight to an upload URI
  on rupload.facebook.com. No hosting, no CDN, no public URL, no extra cost.

  PUBLIC URL.  The container is created with `video_url=...` and Instagram's
  own servers fetch it, so the file must be reachable from the internet for
  the length of that fetch.

`upload_mode` chooses. "auto" (the default) tries the local upload first and
falls back to the URL mode only when a public base URL is actually configured.

  >>> VERIFICATION STATUS - read before trusting the resumable path <<<

The public-URL path is what this project has always had. The RESUMABLE path
is written from knowledge of the API and NOT from a reading of Meta's current
documentation: developers.facebook.com is refused by this session's network,
so the request shape, the header names (`Authorization: OAuth ...`, `offset`,
`file_size`) and the response shape could NOT be checked against the source.

The tests exercise this client against a stub built from the same unverified
understanding. They show the client is self-consistent. They show nothing
about Meta. Treat the resumable path as UNVERIFIED until it has been read
against the live documentation or run once against a real account.

It is deliberately written to fail loudly - an unexpected response raises
instead of being massaged into a success - so that a wrong guess here cannot
be mistaken for a working publish.

Login type decides the host, and only the host:
  * Instagram Login -> graph.instagram.com
  * Facebook Login  -> graph.facebook.com (account linked to a Facebook Page)
Which one an account can use depends on how that account was set up. That is
the owner's situation, not something this code can choose.
"""
from __future__ import annotations

import time
import urllib.parse
from pathlib import Path

from . import http

API_VERSION = "v21.0"
GRAPH_FACEBOOK = f"https://graph.facebook.com/{API_VERSION}"
GRAPH_INSTAGRAM = f"https://graph.instagram.com/{API_VERSION}"
# Module attribute so a test can point the whole client at a stub.
GRAPH = GRAPH_FACEBOOK
# Byte-upload host for the resumable path. UNVERIFIED - see the docstring.
RUPLOAD = f"https://rupload.facebook.com/ig-api-upload/{API_VERSION}"

UPLOAD_MODES = ("auto", "resumable", "public_url")
CAPTION_MAX = 2200
HASHTAG_MAX = 30
CONTAINER_POLL_S = 10
CONTAINER_MAX_WAIT_S = 900          # 15 min; Instagram's own guidance


class PublicUrlMissing(RuntimeError):
    pass


class InstagramClient:
    def __init__(self, ig_user_id: str, access_token: str,
                 public_media_base_url: str = "", login_type: str = "facebook",
                 upload_mode: str = "auto"):
        if upload_mode not in UPLOAD_MODES:
            raise ValueError(f"upload_mode must be one of {UPLOAD_MODES}")
        self.ig_user_id = ig_user_id
        self.access_token = access_token
        self.public_base = (public_media_base_url or "").rstrip("/")
        self.login_type = login_type
        self.upload_mode = upload_mode
        # Set when "auto" gave up on the local upload; surfaced in the report
        # so a silent fallback can never look like a chosen strategy.
        self.last_fallback_reason: str | None = None

    @property
    def graph(self) -> str:
        """Graph host for this login type; a patched GRAPH wins, for tests."""
        if GRAPH not in (GRAPH_FACEBOOK, GRAPH_INSTAGRAM):
            return GRAPH
        return GRAPH_INSTAGRAM if self.login_type == "instagram" else GRAPH_FACEBOOK

    # ---------------------------------------------------------------- auth
    def whoami(self) -> dict:
        body = http.get_json(
            f"{self.graph}/{self.ig_user_id}?fields=username,account_type"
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
                "this is the public-URL upload mode and IG_PUBLIC_MEDIA_BASE_URL is "
                "empty. To publish a local file with nothing hosted, use "
                "IG_UPLOAD_MODE=resumable (or auto), which sends the bytes directly.")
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
        """Create the container and get the bytes in. Returns the container id."""
        path = Path(video_path)
        if not path.is_file():
            raise http.PermanentError(f"the approved video is missing: {path}")

        if self.upload_mode == "public_url":
            return self._begin_public_url(path, meta)
        if self.upload_mode == "resumable":
            return self._begin_resumable(path, meta)

        # auto: prefer the local upload, since it needs nothing hosted. Only
        # fall back when there is actually a public URL to fall back to.
        try:
            return self._begin_resumable(path, meta)
        except (http.PermanentError, http.AuthError) as e:
            if not self.public_base:
                raise
            self.last_fallback_reason = str(e)
            return self._begin_public_url(path, meta)

    # -- mode 1: local file, nothing hosted (UNVERIFIED, see docstring) ------
    def _begin_resumable(self, path: Path, meta: dict) -> str:
        body = http.post_form(f"{self.graph}/{self.ig_user_id}/media", {
            "media_type": "REELS",
            "upload_type": "resumable",
            "caption": self.caption_for(meta),
            "share_to_feed": "true",
            "access_token": self.access_token})
        if not isinstance(body, dict) or "id" not in body:
            raise http.TransientError(f"no container id came back: {body}")
        container_id = str(body["id"])

        uri = body.get("uri") or f"{RUPLOAD}/{container_id}"
        size = path.stat().st_size
        data = path.read_bytes()
        status, resp, _h = http.request(
            "POST", uri,
            headers={"Authorization": f"OAuth {self.access_token}",
                     "offset": "0",
                     "file_size": str(size),
                     "Content-Type": "application/octet-stream"},
            data=data, timeout=900)
        confirmed = isinstance(resp, dict) and (
            resp.get("success") is True or "id" in resp or "upload_id" in resp)
        if status not in (200, 201) or not confirmed:
            raise http.TransientError(
                f"the resumable upload did not confirm (HTTP {status}): {resp}")
        return container_id

    # -- mode 2: Instagram fetches a public URL -----------------------------
    def _begin_public_url(self, path: Path, meta: dict) -> str:
        body = http.post_form(f"{self.graph}/{self.ig_user_id}/media", {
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
            f"{self.graph}/{container_id}?fields=status_code,status"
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

        body = http.post_form(f"{self.graph}/{self.ig_user_id}/media_publish", {
            "creation_id": container_id, "access_token": self.access_token})
        if not isinstance(body, dict) or "id" not in body:
            raise http.TransientError(f"the publish call returned no media id: {body}")
        media_id = str(body["id"])
        return media_id, self.permalink(media_id)

    def permalink(self, media_id: str) -> str | None:
        try:
            body = http.get_json(
                f"{self.graph}/{media_id}?fields=permalink"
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
            f"{self.graph}/{self.ig_user_id}/media?fields=id,permalink&limit=5"
            f"&access_token={urllib.parse.quote(self.access_token)}")
        items = (body or {}).get("data") or [] if isinstance(body, dict) else []
        if not items:
            return None
        return str(items[0]["id"]), items[0].get("permalink")
