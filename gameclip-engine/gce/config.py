"""Configuration loading plus the zero-budget guard rails.

Two rules this module exists to enforce:
  1. No paid service may be reached while PAID_SERVICES_ENABLED is false.
  2. The development session must not be running on a paid LLM API key.
Neither check ever prints a secret value.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

TRUE_WORDS = {"1", "true", "yes", "on"}

# Env vars that would mean an LLM call is being billed to a key.
PAID_LLM_KEY_VARS = (
    "ANTHROPIC_API_KEY",
    "ANTHROPIC_AUTH_TOKEN",
    "CLAUDE_API_KEY",
    "OPENAI_API_KEY",
    "GEMINI_API_KEY",
    "GOOGLE_API_KEY",
    "AZURE_OPENAI_API_KEY",
    "MISTRAL_API_KEY",
    "GROQ_API_KEY",
)


class PaidServiceBlocked(RuntimeError):
    """Raised when code tries to use a paid service while the guard is on."""


def _bool(name: str, default: bool) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    return raw.strip().lower() in TRUE_WORDS


def _int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def load_dotenv(path: str | Path = ".env") -> None:
    """Minimal .env loader. Existing environment always wins."""
    p = Path(path)
    if not p.is_file():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.split(" #")[0].strip().strip('"').strip("'")
        os.environ.setdefault(key, value)


@dataclass(frozen=True)
class Config:
    paid_services_enabled: bool = False
    paid_api_budget: int = 0
    require_human_approval: bool = True
    auto_approval: bool = False
    publish_mode: str = "approved_only"
    dry_run: bool = True

    voiceover_enabled: bool = False
    subtitles_enabled: bool = False
    on_video_text_enabled: bool = False
    metadata_style: str = "game_character_event"

    render_concurrency: int = 1
    max_pending_review: int = 10
    max_search_requests_per_day: int = 10
    max_drafts_per_day: int = 3

    data_dir: Path = Path("./var")
    db_path: Path = Path("./var/gameclip.db")
    storage_backend: str = "local"
    tmp_max_bytes: int = 5 * 1024**3
    tmp_max_age_hours: int = 72

    panel_host: str = "127.0.0.1"
    panel_port: int = 8765
    panel_user: str = "owner"
    panel_password_hash: str = ""
    panel_session_secret: str = ""

    display_tz: str = "Europe/Istanbul"

    youtube_api_key: str = ""
    enable_wikimedia_discovery: bool = True
    enable_archiveorg_discovery: bool = True
    enable_peertube_discovery: bool = True
    enable_youtube_cc_discovery: bool = False
    enable_dailymotion_discovery: bool = True
    enable_rutube_discovery: bool = True

    youtube_channel_id: str = ""
    youtube_default_privacy: str = "private"
    ig_user_id: str = ""

    # Account credentials live in files, never in the database and never in git.
    # .gitignore already excludes var/.
    youtube_token_path: Path = Path("./var/secrets/youtube_token.json")
    ig_token_path: Path = Path("./var/secrets/instagram_token.txt")
    # Instagram fetches the video over HTTP; it accepts no upload. Without a
    # public URL for the rendered file, Reels publishing cannot run at all.
    ig_public_media_base_url: str = ""
    # "facebook" (Page-linked) or "instagram" (Instagram Login). Decides the
    # Graph host only.
    ig_login_type: str = "facebook"
    # auto | resumable | public_url. auto prefers the local upload, which
    # needs no hosting at all.
    ig_upload_mode: str = "auto"
    drive_token_path: Path = Path("./var/secrets/drive_token.json")
    drive_folder_id: str = ""

    warnings: tuple[str, ...] = field(default=())

    # ---- guards -------------------------------------------------------
    def require_free(self, what: str) -> None:
        """Call before touching anything that could cost money."""
        if not self.paid_services_enabled or self.paid_api_budget <= 0:
            raise PaidServiceBlocked(
                f"{what} is a paid service and PAID_SERVICES_ENABLED is off "
                f"(budget={self.paid_api_budget}). Refusing; no paid fallback exists."
            )

    @property
    def approval_gate_active(self) -> bool:
        """Human approval is required unless BOTH flags are explicitly flipped."""
        return self.require_human_approval or not self.auto_approval


def detect_paid_llm_keys() -> list[str]:
    """Names (never values) of paid LLM key vars that are set and non-empty."""
    return [n for n in PAID_LLM_KEY_VARS if os.environ.get(n, "").strip()]


def load(dotenv_path: str | Path = ".env") -> Config:
    load_dotenv(dotenv_path)
    warnings: list[str] = []

    paid_keys = detect_paid_llm_keys()
    if paid_keys:
        warnings.append(
            "paid LLM API key env vars are set: "
            + ", ".join(paid_keys)
            + " - this project never calls them; unset them to be certain no call is billed"
        )

    publish_mode = os.environ.get("PUBLISH_MODE", "approved_only").strip() or "approved_only"
    if publish_mode != "approved_only":
        warnings.append(
            f"PUBLISH_MODE={publish_mode!r} is not 'approved_only'; the approval gate still applies"
        )

    data_dir = Path(os.environ.get("GCE_DATA_DIR", "./var"))
    cfg = Config(
        paid_services_enabled=_bool("PAID_SERVICES_ENABLED", False),
        paid_api_budget=_int("PAID_API_BUDGET", 0),
        require_human_approval=_bool("REQUIRE_HUMAN_APPROVAL", True),
        auto_approval=_bool("AUTO_APPROVAL", False),
        publish_mode=publish_mode,
        dry_run=_bool("DRY_RUN", True),
        voiceover_enabled=_bool("VOICEOVER_ENABLED", False),
        subtitles_enabled=_bool("SUBTITLES_ENABLED", False),
        on_video_text_enabled=_bool("ON_VIDEO_TEXT_ENABLED", False),
        metadata_style=os.environ.get("METADATA_STYLE", "game_character_event"),
        render_concurrency=_int("RENDER_CONCURRENCY", 1),
        max_pending_review=_int("MAX_PENDING_REVIEW", 10),
        max_search_requests_per_day=_int("MAX_SEARCH_REQUESTS_PER_DAY", 10),
        max_drafts_per_day=_int("MAX_DRAFTS_PER_DAY", 3),
        data_dir=data_dir,
        db_path=Path(os.environ.get("GCE_DB_PATH", str(data_dir / "gameclip.db"))),
        storage_backend=os.environ.get("STORAGE_BACKEND", "local"),
        tmp_max_bytes=_int("TMP_MAX_BYTES", 5 * 1024**3),
        tmp_max_age_hours=_int("TMP_MAX_AGE_HOURS", 72),
        panel_host=os.environ.get("PANEL_HOST", "127.0.0.1"),
        panel_port=_int("PANEL_PORT", 8765),
        panel_user=os.environ.get("PANEL_USER", "owner"),
        panel_password_hash=os.environ.get("PANEL_PASSWORD_HASH", ""),
        panel_session_secret=os.environ.get("PANEL_SESSION_SECRET", ""),
        display_tz=os.environ.get("DISPLAY_TZ", "Europe/Istanbul"),
        youtube_api_key=os.environ.get("YOUTUBE_API_KEY", ""),
        enable_wikimedia_discovery=_bool("ENABLE_WIKIMEDIA_DISCOVERY", True),
        enable_archiveorg_discovery=_bool("ENABLE_ARCHIVEORG_DISCOVERY", True),
        enable_peertube_discovery=_bool("ENABLE_PEERTUBE_DISCOVERY", True),
        enable_youtube_cc_discovery=_bool("ENABLE_YOUTUBE_CC_DISCOVERY", False),
        enable_dailymotion_discovery=_bool("ENABLE_DAILYMOTION_DISCOVERY", True),
        enable_rutube_discovery=_bool("ENABLE_RUTUBE_DISCOVERY", True),
        youtube_channel_id=os.environ.get("YOUTUBE_CHANNEL_ID", ""),
        youtube_token_path=Path(os.environ.get(
            "YOUTUBE_TOKEN_PATH", "./var/secrets/youtube_token.json")),
        ig_token_path=Path(os.environ.get(
            "IG_TOKEN_PATH", "./var/secrets/instagram_token.txt")),
        ig_public_media_base_url=os.environ.get("IG_PUBLIC_MEDIA_BASE_URL", ""),
        ig_login_type=os.environ.get("IG_LOGIN_TYPE", "facebook"),
        ig_upload_mode=os.environ.get("IG_UPLOAD_MODE", "auto"),
        drive_token_path=Path(os.environ.get(
            "DRIVE_TOKEN_PATH", "./var/secrets/drive_token.json")),
        drive_folder_id=os.environ.get("DRIVE_FOLDER_ID", ""),
        youtube_default_privacy=os.environ.get("YOUTUBE_DEFAULT_PRIVACY", "private"),
        ig_user_id=os.environ.get("IG_USER_ID", ""),
        warnings=tuple(warnings),
    )
    if cfg.voiceover_enabled or cfg.subtitles_enabled or cfg.on_video_text_enabled:
        raise RuntimeError(
            "VOICEOVER/SUBTITLES/ON_VIDEO_TEXT are not implemented in v1 by design; "
            "set them to false"
        )
    return cfg
