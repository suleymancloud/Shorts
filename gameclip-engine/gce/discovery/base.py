"""Shared plumbing for discovery providers.

Every provider obeys the same contract:
  * ask the daily request ceiling first, and the stop switch;
  * make plain HTTPS GETs with no paid service anywhere;
  * return Candidates carrying RECORDED facts only.

A provider never decides that something is usable. It fills in what the source
says about itself; gce.rights decides, and the default is review-required.
All text coming back (titles, descriptions, file names) is untrusted data: it is
stored and shown, never executed and never treated as event evidence.
"""
from __future__ import annotations

import json
import socket
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field

USER_AGENT = "GameClipEngine/0.1 (free, non-commercial research; contact via repo owner)"
TIMEOUT = 25


class ProviderBlocked(RuntimeError):
    """The provider could not be reached at all (network policy, DNS, proxy)."""


@dataclass
class Candidate:
    provider: str
    page_url: str
    file_url: str | None = None
    title_hint: str | None = None
    creator: str | None = None
    license_code: str | None = None
    license_url: str | None = None
    acquisition_method: str = "UNKNOWN"
    duration_s: float | None = None
    page_text: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class ProviderResult:
    provider: str
    requests_made: int = 0
    candidates: list[Candidate] = field(default_factory=list)
    error: str | None = None

    @property
    def blocked(self) -> bool:
        return self.error is not None


def preflight(host: str) -> tuple[bool, str]:
    """Is this host reachable at all? Distinguishes 'blocked' from 'nothing found'."""
    req = urllib.request.Request(f"https://{host}/", method="HEAD",
                                 headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return True, f"HTTP {resp.status}"
    except urllib.error.HTTPError as e:
        return True, f"HTTP {e.code}"          # answered, so reachable
    except urllib.error.URLError as e:
        return False, f"unreachable: {e.reason}"
    except (socket.timeout, TimeoutError):
        return False, "unreachable: timeout"
    except Exception as e:                      # noqa: BLE001
        return False, f"unreachable: {type(e).__name__}: {e}"


def get_json(url: str, params: dict | None = None) -> dict:
    if params:
        url = url + ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT,
                                               "Accept": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8", "replace"))
    except urllib.error.HTTPError as e:
        body = e.read()[:400].decode("utf-8", "replace")
        raise ProviderBlocked(f"HTTP {e.code} from {urllib.parse.urlsplit(url).netloc}: {body}")
    except urllib.error.URLError as e:
        raise ProviderBlocked(f"cannot reach {urllib.parse.urlsplit(url).netloc}: {e.reason}")
    except (socket.timeout, TimeoutError):
        raise ProviderBlocked(f"timeout talking to {urllib.parse.urlsplit(url).netloc}")
