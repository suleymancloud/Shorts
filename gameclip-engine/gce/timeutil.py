"""Time handling: persist UTC, display Europe/Istanbul."""
from __future__ import annotations

from datetime import datetime, timezone
from zoneinfo import ZoneInfo

UTC = timezone.utc


def now_utc() -> datetime:
    return datetime.now(UTC)


def utc_iso(dt: datetime | None = None) -> str:
    """Canonical storage format: RFC3339 in UTC with a trailing Z."""
    dt = dt or now_utc()
    if dt.tzinfo is None:
        raise ValueError("naive datetime refused; always pass an aware datetime")
    return dt.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def parse_utc(value: str) -> datetime:
    raw = value.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    dt = datetime.fromisoformat(raw)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def to_display(value: str | datetime, tz_name: str = "Europe/Istanbul") -> str:
    """Render a stored UTC timestamp in the owner's local zone, for the panel only."""
    dt = parse_utc(value) if isinstance(value, str) else value
    local = dt.astimezone(ZoneInfo(tz_name))
    return local.strftime("%Y-%m-%d %H:%M") + f" {local.tzname()}"
