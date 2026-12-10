"""File acquisition and import.

Three inputs, all of them real:
  * `from_url`    - a direct media URL the provider permits fetching
  * `from_local`  - a file already on disk (owner recording, creator-sent file,
                    or a technical test fixture)
  * `from_storage`- a file in the configured storage backend (Drive later)

Four things stay separate, exactly as the project requires:
  discovery -> acquisition -> use/publish scope -> the owner's approval of a
  specific rendered version. This module decides acquisition and scope only.
  It never decides approval, and it never upgrades an unknown scope to
  publishable.

Nothing here defeats an access control, a login, a paywall or DRM. A URL that
answers 401/403 is parked, not worked around.
"""
from __future__ import annotations

import socket
import sqlite3
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from . import media, permissions
from .timeutil import utc_iso

USER_AGENT = "GameClipEngine/0.1 (free, non-commercial; contact via repo owner)"

# What may justify use. Anything else is UNKNOWN and stays local-only.
RIGHTS_BASES = {"open_licence", "creator_permission", "own_recording",
                "provider_terms", "UNKNOWN"}
ACQUISITION_METHODS = {"direct_file", "api_export", "creator_provided",
                       "own_recording", "local_import", "storage_backend", "UNKNOWN"}

MAX_BYTES = 2 * 1024 ** 3          # 2 GiB ceiling per file
MIN_BYTES = 32 * 1024              # anything smaller is not a usable video
ALLOWED_CONTENT_TYPES = ("video/", "application/octet-stream", "binary/octet-stream")


class IngestRefused(RuntimeError):
    """The file was not taken in, and why."""


class IngestBlocked(RuntimeError):
    """The source could not be reached or refused us. Park it, do not work around."""


@dataclass
class Ingested:
    asset_id: int
    path: Path
    sha256: str
    probe: media.Probe
    publish_scope: str
    scope_reason: str
    duplicate_of: int | None = None


# --------------------------------------------------------------------------
# scope decision
# --------------------------------------------------------------------------
def decide_publish_scope(conn: sqlite3.Connection, *, rights_basis: str,
                         publisher_policy_state: str = "UNVERIFIED",
                         permission_id: int | None = None,
                         licence_allows_commercial: bool | None = None,
                         music_status: str = "UNKNOWN") -> tuple[str, str]:
    """PUBLISHABLE only when the use is actually covered; otherwise LOCAL_ONLY.

    LOCAL_ONLY is a working state, not a rejection: the file can be edited and a
    private preview produced. Publishing stays shut.
    """
    reasons: list[str] = []

    if rights_basis not in RIGHTS_BASES:
        raise ValueError(f"rights_basis must be one of {sorted(RIGHTS_BASES)}")

    uploader_ok = False
    if rights_basis == "open_licence":
        if licence_allows_commercial:
            uploader_ok = True
            reasons.append("open licence covers commercial editing and republication")
        else:
            reasons.append("licence recorded but it does not cover commercial republication")
    elif rights_basis == "creator_permission":
        if permission_id is None:
            reasons.append("rights basis is creator permission but no permission is attached")
        else:
            ok, why = permissions.usable_permission(conn, permission_id)
            reasons.append(f"creator permission #{permission_id}: {why}")
            uploader_ok = ok
    elif rights_basis == "own_recording":
        uploader_ok = True
        reasons.append("recorded by the channel owner, so no uploader rights question arises")
    elif rights_basis == "provider_terms":
        if licence_allows_commercial:
            uploader_ok = True
            reasons.append("the provider's own terms cover this use")
        else:
            reasons.append("provider terms recorded but the commercial scope is not established")
    else:
        reasons.append("no rights basis recorded")

    # The game publisher is an independent gate, whatever the uploader granted.
    publisher_ok = publisher_policy_state in {"PERMITS", "PERMITS_WITH_CONDITIONS"}
    if not publisher_ok:
        reasons.append(f"game publisher policy is {publisher_policy_state}")

    if music_status == "THIRD_PARTY":
        reasons.append("third-party music present; its rights are separate")
        publisher_ok = publisher_ok and False

    scope = "PUBLISHABLE" if (uploader_ok and publisher_ok) else "LOCAL_ONLY"
    if scope == "LOCAL_ONLY":
        reasons.append("editing and a private preview are allowed; publishing stays blocked")
    return scope, " | ".join(reasons)


# --------------------------------------------------------------------------
# acquisition
# --------------------------------------------------------------------------
def _head(url: str) -> tuple[int, str, int | None]:
    req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            length = r.headers.get("Content-Length")
            return r.status, (r.headers.get("Content-Type") or ""), \
                (int(length) if length and length.isdigit() else None)
    except urllib.error.HTTPError as e:
        return e.code, (e.headers.get("Content-Type") or ""), None
    except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
        raise IngestBlocked(f"cannot reach {url}: {e}") from e


def download(url: str, dest: Path, *, max_bytes: int = MAX_BYTES) -> Path:
    """Plain HTTPS GET with a size ceiling. No login, no token, no bypass."""
    status, ctype, length = _head(url)
    if status in (401, 403):
        raise IngestBlocked(
            f"{url} answered HTTP {status}: it is access controlled. Parked - "
            "no attempt is made to get around it.")
    if status >= 400:
        raise IngestBlocked(f"{url} answered HTTP {status}")
    if ctype and not any(ctype.startswith(a) for a in ALLOWED_CONTENT_TYPES):
        raise IngestRefused(f"content type {ctype!r} is not a media type")
    if length is not None and length > max_bytes:
        raise IngestRefused(f"file is {length} bytes, over the {max_bytes} ceiling")

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    written = 0
    try:
        with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as fh:
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                written += len(chunk)
                if written > max_bytes:
                    fh.close()
                    dest.unlink(missing_ok=True)
                    raise IngestRefused(f"download exceeded the {max_bytes} byte ceiling")
                fh.write(chunk)
    except urllib.error.HTTPError as e:
        dest.unlink(missing_ok=True)
        raise IngestBlocked(f"{url} answered HTTP {e.code} during transfer") from e
    except (urllib.error.URLError, socket.timeout, TimeoutError) as e:
        dest.unlink(missing_ok=True)
        raise IngestBlocked(f"transfer from {url} failed: {e}") from e
    return dest


# --------------------------------------------------------------------------
# registration
# --------------------------------------------------------------------------
def _integrity(path: Path) -> tuple[media.Probe, bool, str]:
    size = path.stat().st_size
    if size < MIN_BYTES:
        raise IngestRefused(f"file is only {size} bytes; not a usable video")
    if size > MAX_BYTES:
        raise IngestRefused(f"file is {size} bytes, over the {MAX_BYTES} ceiling")
    if path.suffix.lower() not in media.VIDEO_SUFFIXES:
        raise IngestRefused(f"suffix {path.suffix!r} is not a supported video container")
    p = media.probe(path)                      # raises if there is no video stream
    if p.duration_s <= 0.5:
        raise IngestRefused(f"duration {p.duration_s}s is too short to use")
    ok, detail = media.decode_check(path)
    return p, ok, detail


def register(conn: sqlite3.Connection, path: Path, *, source_id: int | None,
             acquisition_method: str, rights_basis: str,
             publisher_policy_state: str = "UNVERIFIED",
             permission_id: int | None = None,
             licence_allows_commercial: bool | None = None,
             music_status: str = "UNKNOWN",
             origin_url: str | None = None, creator: str | None = None,
             attribution_text: str | None = None,
             rights_evidence_url: str | None = None,
             label: str | None = None) -> Ingested:
    """Check the file, hash it, decide its publish scope, and record it once."""
    if acquisition_method not in ACQUISITION_METHODS:
        raise ValueError(f"acquisition_method must be one of {sorted(ACQUISITION_METHODS)}")
    path = Path(path).resolve()
    probe_result, integrity_ok, detail = _integrity(path)
    digest = media.sha256_file(path)

    existing = conn.execute("SELECT id FROM assets WHERE file_sha256=?", (digest,)).fetchone()
    if existing:
        scope, reason = decide_publish_scope(
            conn, rights_basis=rights_basis,
            publisher_policy_state=publisher_policy_state,
            permission_id=permission_id,
            licence_allows_commercial=licence_allows_commercial,
            music_status=music_status)
        return Ingested(asset_id=int(existing["id"]), path=path, sha256=digest,
                        probe=probe_result, publish_scope=scope, scope_reason=reason,
                        duplicate_of=int(existing["id"]))

    scope, reason = decide_publish_scope(
        conn, rights_basis=rights_basis,
        publisher_policy_state=publisher_policy_state,
        permission_id=permission_id,
        licence_allows_commercial=licence_allows_commercial,
        music_status=music_status)

    cur = conn.execute(
        "INSERT INTO assets(source_id,path,file_sha256,bytes,container,duration_s,width,"
        "height,fps,has_audio,integrity_ok,integrity_detail,fetched_at,acquisition_method,"
        "rights_basis,rights_evidence_url,attribution_text,publish_scope,"
        "publish_scope_reason,processing_state,origin_url,creator,label,permission_id) "
        "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (source_id, str(path), digest, path.stat().st_size, probe_result.container,
         probe_result.duration_s, probe_result.width, probe_result.height,
         probe_result.fps, int(probe_result.has_audio), int(integrity_ok), detail,
         utc_iso(), acquisition_method, rights_basis, rights_evidence_url,
         attribution_text, scope, reason, "IMPORTED", origin_url, creator, label,
         permission_id),
    )
    return Ingested(asset_id=int(cur.lastrowid), path=path, sha256=digest,
                    probe=probe_result, publish_scope=scope, scope_reason=reason)


def from_local(conn: sqlite3.Connection, path: str | Path, **kw) -> Ingested:
    p = Path(path)
    if not p.is_file():
        raise IngestRefused(f"no such file: {path}")
    kw.setdefault("acquisition_method", "local_import")
    kw.setdefault("rights_basis", "UNKNOWN")
    kw.setdefault("source_id", None)
    return register(conn, p, **kw)


def from_url(conn: sqlite3.Connection, url: str, dest_dir: Path, **kw) -> Ingested:
    name = (urllib.parse.urlsplit(url).path.rsplit("/", 1)[-1] or "download.mp4")
    if Path(name).suffix.lower() not in media.VIDEO_SUFFIXES:
        name += ".mp4"
    dest = download(url, Path(dest_dir) / name)
    kw.setdefault("acquisition_method", "direct_file")
    kw.setdefault("rights_basis", "UNKNOWN")
    kw.setdefault("source_id", None)
    kw.setdefault("origin_url", url)
    return register(conn, dest, **kw)


def from_storage(conn: sqlite3.Connection, backend, handle: str, dest_dir: Path,
                 **kw) -> Ingested:
    dest = Path(dest_dir) / Path(handle).name
    backend.get(handle, dest)
    kw.setdefault("acquisition_method", "storage_backend")
    kw.setdefault("rights_basis", "UNKNOWN")
    kw.setdefault("source_id", None)
    return register(conn, dest, **kw)


def park_source(conn: sqlite3.Connection, source_id: int, reason: str) -> None:
    """A candidate with no permitted acquisition route waits; the scan moves on."""
    conn.execute(
        "UPDATE sources SET parked_at=?, parked_reason=?, status='SOURCE_REVIEW_REQUIRED' "
        "WHERE id=?", (utc_iso(), reason, source_id))


import urllib.parse  # noqa: E402  (used by from_url)
