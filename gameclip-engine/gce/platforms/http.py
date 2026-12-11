"""A very small HTTP helper over urllib.

Why not `requests`: it is not a dependency of this project and does not need to
become one. Everything here is stdlib.

The three error classes matter to the publish worker, because they mean
different things to a queue that must never upload the same video twice:

  AuthError      - the token is wrong or expired. Retrying as-is cannot help.
  TransientError - the platform had a bad moment (5xx, 429, socket). Safe to
                   retry the SAME step later.
  PermanentError - the platform rejected the request itself (4xx). Retrying the
                   same request will be rejected the same way.

An error that is none of these - a dropped connection in the middle of a
publish call - is deliberately left to propagate, because the result is then
genuinely unknown and the worker parks the intent instead of guessing.
"""
from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any

USER_AGENT = "gameclip-engine/0.1"
DEFAULT_TIMEOUT = 60


class AuthError(RuntimeError):
    pass


class TransientError(RuntimeError):
    pass


class PermanentError(RuntimeError):
    pass


def _raise_for(status: int, body: str, url: str) -> None:
    short = body[:400].replace("\n", " ")
    if status in (401, 403):
        raise AuthError(f"{status} from {url}: {short}")
    if status == 429 or 500 <= status < 600:
        raise TransientError(f"{status} from {url}: {short}")
    if 400 <= status < 500:
        raise PermanentError(f"{status} from {url}: {short}")


def request(method: str, url: str, *, headers: dict[str, str] | None = None,
            data: bytes | None = None, timeout: int = DEFAULT_TIMEOUT,
            expect_json: bool = True) -> tuple[int, Any, dict[str, str]]:
    """One HTTP round trip. Returns (status, parsed_body_or_text, headers)."""
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("User-Agent", USER_AGENT)
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
            status, hdrs = r.status, dict(r.headers)
    except urllib.error.HTTPError as e:
        raw = e.read()
        status, hdrs = e.code, dict(e.headers or {})
        _raise_for(status, raw.decode("utf-8", "replace"), url)
    except urllib.error.URLError as e:                        # DNS, TLS, refused
        raise TransientError(f"{url} unreachable: {e.reason}") from e

    text = raw.decode("utf-8", "replace")
    if expect_json and text.strip():
        try:
            return status, json.loads(text), hdrs
        except json.JSONDecodeError:
            return status, text, hdrs
    return status, text, hdrs


def get_json(url: str, headers: dict[str, str] | None = None, **kw):
    return request("GET", url, headers=headers, **kw)[1]


def post_json(url: str, payload: dict, headers: dict[str, str] | None = None, **kw):
    h = {"Content-Type": "application/json", **(headers or {})}
    return request("POST", url, headers=h,
                   data=json.dumps(payload).encode("utf-8"), **kw)[1]


def post_form(url: str, fields: dict[str, str],
              headers: dict[str, str] | None = None, **kw):
    h = {"Content-Type": "application/x-www-form-urlencoded", **(headers or {})}
    return request("POST", url, headers=h,
                   data=urllib.parse.urlencode(fields).encode("utf-8"), **kw)[1]


def retrying(fn, *, attempts: int = 3, base_delay: float = 2.0, sleep=time.sleep):
    """Retry only TransientError, with a backoff. Never retries Auth/Permanent."""
    last: Exception | None = None
    for i in range(attempts):
        try:
            return fn()
        except TransientError as e:
            last = e
            if i < attempts - 1:
                sleep(base_delay * (2 ** i))
    raise last            # type: ignore[misc]
