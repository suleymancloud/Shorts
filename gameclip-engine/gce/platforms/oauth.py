"""Google OAuth for the YouTube Data API, installed-application flow.

The whole flow, and where each part runs:

  1. You create an OAuth client of type "Desktop app" in Google Cloud Console
     and download the client id and secret. Free; no billing account needed for
     the YouTube Data API's free quota.
  2. `authorize_url()` builds the consent URL. You open it in YOUR browser and
     sign in as the channel owner. This step cannot happen on a headless
     machine, and this module does not pretend otherwise.
  3. Google redirects to the loopback address with `?code=...`. `wait_for_code`
     runs a one-request local server to catch it, so nothing is pasted by hand.
  4. `exchange_code()` turns that into a refresh token, stored in a file that
     `.gitignore` already excludes.
  5. From then on `access_token()` refreshes silently. No browser, no prompts.

The token file is the account. It is never printed, never logged and never
committed.
"""
from __future__ import annotations

import json
import os
import secrets
import stat
import urllib.parse
from dataclasses import dataclass
from pathlib import Path

from . import http
from ..timeutil import now_utc, utc_iso, parse_utc

AUTH_ENDPOINT = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_ENDPOINT = "https://oauth2.googleapis.com/token"
YOUTUBE_UPLOAD_SCOPE = "https://www.googleapis.com/auth/youtube.upload"
YOUTUBE_READONLY_SCOPE = "https://www.googleapis.com/auth/youtube.readonly"
DRIVE_FILE_SCOPE = "https://www.googleapis.com/auth/drive.file"

# 60s of slack, so a token is never used in the second it expires.
EXPIRY_SKEW_S = 60


class OAuthNotConfigured(RuntimeError):
    pass


@dataclass
class Token:
    access_token: str
    refresh_token: str
    expires_at: str
    scopes: tuple[str, ...]
    client_id: str
    client_secret: str
    account_hint: str = ""

    def expired(self) -> bool:
        return (parse_utc(self.expires_at) - now_utc()).total_seconds() <= EXPIRY_SKEW_S

    def to_json(self) -> str:
        return json.dumps({
            "access_token": self.access_token, "refresh_token": self.refresh_token,
            "expires_at": self.expires_at, "scopes": list(self.scopes),
            "client_id": self.client_id, "client_secret": self.client_secret,
            "account_hint": self.account_hint}, indent=2)


def load(path: Path) -> Token:
    p = Path(path)
    if not p.is_file():
        raise OAuthNotConfigured(
            f"no OAuth token at {p}. Run `python3 -m gce.cli yt-connect` on a machine "
            f"with a browser, signed in as the channel owner.")
    d = json.loads(p.read_text(encoding="utf-8"))
    missing = [k for k in ("refresh_token", "client_id", "client_secret") if not d.get(k)]
    if missing:
        raise OAuthNotConfigured(f"{p} is missing: {', '.join(missing)}")
    return Token(access_token=d.get("access_token", ""),
                 refresh_token=d["refresh_token"],
                 expires_at=d.get("expires_at", "1970-01-01T00:00:00Z"),
                 scopes=tuple(d.get("scopes", ())),
                 client_id=d["client_id"], client_secret=d["client_secret"],
                 account_hint=d.get("account_hint", ""))


def save(path: Path, token: Token) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(token.to_json(), encoding="utf-8")
    try:                                   # best effort; Windows ignores the mode
        os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        pass


def refresh(token: Token) -> Token:
    """Exchange the refresh token for a fresh access token."""
    body = http.post_form(TOKEN_ENDPOINT, {
        "client_id": token.client_id, "client_secret": token.client_secret,
        "refresh_token": token.refresh_token, "grant_type": "refresh_token"})
    if not isinstance(body, dict) or "access_token" not in body:
        raise http.AuthError(f"the refresh did not return an access token: {body}")
    from datetime import timedelta
    token.access_token = body["access_token"]
    token.expires_at = utc_iso(now_utc() + timedelta(seconds=int(body.get("expires_in", 3600))))
    return token


def access_token(path: Path) -> str:
    """The token to put in an Authorization header. Refreshes and persists if stale."""
    tok = load(path)
    if tok.expired() or not tok.access_token:
        tok = refresh(tok)
        save(path, tok)
    return tok.access_token


def authorize_url(client_id: str, redirect_uri: str, scopes: tuple[str, ...],
                  state: str) -> str:
    return AUTH_ENDPOINT + "?" + urllib.parse.urlencode({
        "client_id": client_id, "redirect_uri": redirect_uri, "response_type": "code",
        "scope": " ".join(scopes), "access_type": "offline", "prompt": "consent",
        "state": state})


def exchange_code(client_id: str, client_secret: str, code: str, redirect_uri: str,
                  scopes: tuple[str, ...]) -> Token:
    body = http.post_form(TOKEN_ENDPOINT, {
        "client_id": client_id, "client_secret": client_secret, "code": code,
        "redirect_uri": redirect_uri, "grant_type": "authorization_code"})
    if not isinstance(body, dict) or "refresh_token" not in body:
        raise http.AuthError(
            "Google returned no refresh token. This happens when the app was already "
            "authorised; revoke it at myaccount.google.com/permissions and try again.")
    from datetime import timedelta
    return Token(access_token=body["access_token"], refresh_token=body["refresh_token"],
                 expires_at=utc_iso(now_utc() + timedelta(seconds=int(body.get("expires_in", 3600)))),
                 scopes=scopes, client_id=client_id, client_secret=client_secret)


def wait_for_code(port: int, state: str, timeout_s: int = 300) -> str:
    """Serve exactly one loopback redirect and return its `code`.

    Runs on the machine with the browser, during `yt-connect`, and nowhere else.
    """
    import http.server as _hs
    caught: dict[str, str] = {}

    class Handler(_hs.BaseHTTPRequestHandler):
        def do_GET(self):                                     # noqa: N802
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            page = "Bu sekmeyi kapatabilirsiniz."
            if q.get("state", [""])[0] != state:
                page = "state uyusmadi; baglanti reddedildi."
            elif "code" in q:
                caught["code"] = q["code"][0]
            elif "error" in q:
                page = f"Google hata dondurdu: {q['error'][0]}"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(f"<html><body><p>{page}</p></body></html>".encode())

        def log_message(self, *a):                            # keep the console clean
            pass

    srv = _hs.HTTPServer(("127.0.0.1", port), Handler)
    srv.timeout = timeout_s
    srv.handle_request()
    srv.server_close()
    if "code" not in caught:
        raise http.AuthError("no authorization code arrived before the timeout")
    return caught["code"]


def new_state() -> str:
    return secrets.token_urlsafe(24)
