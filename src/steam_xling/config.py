"""Central configuration. All knobs live here; nothing else reads env vars directly."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

# --- Languages we scrape per game (SPEC §4.4) ----------------------------------
# Steam's quirks: it's `schinese` not `chinese`, `koreana` not `korean`.
SCRAPE_LANGUAGES: tuple[str, ...] = (
    "schinese",
    "tchinese",
    "english",
    "japanese",
    "russian",
    "german",
    "koreana",
)

# Map Steam-codes -> our normalized analytical labels. Keep both: scrape with the
# Steam code, analyze with the friendly label.
LANGUAGE_NORMALIZATION: dict[str, str] = {
    "schinese": "zh-Hans",
    "tchinese": "zh-Hant",
    "english": "en",
    "japanese": "ja",
    "russian": "ru",
    "german": "de",
    "koreana": "ko",
}

# --- Rate limiting (SPEC §4.1, §8) ---------------------------------------------
# Steam permits ~200 req / 5 min per IP; we cap at 150 to leave headroom.
STEAM_RATE_BUDGET = 150
STEAM_RATE_WINDOW_SECONDS = 5 * 60

# Per-request HTTP defaults.
HTTP_TIMEOUT_SECONDS = 30.0
HTTP_MAX_RETRIES = 5
HTTP_BACKOFF_INITIAL_SECONDS = 60.0


def _project_root() -> Path:
    # src/steam_xling/config.py -> repo root
    return Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class Settings:
    """Runtime configuration. Constructed once via `get_settings()`."""

    contact_email: str
    db_path: Path
    raw_dir: Path
    export_dir: Path
    twitch_client_id: str | None
    twitch_client_secret: str | None
    opencritic_rapidapi_key: str | None
    opencritic_rapidapi_host: str
    steamid_hmac_salt: str | None
    languages: tuple[str, ...] = field(default=SCRAPE_LANGUAGES)

    @property
    def user_agent(self) -> str:
        # Identify ourselves on every outbound call (SPEC §8).
        return f"steam-xling/0.1 (academic research; {self.contact_email})"


def get_settings() -> Settings:
    root = _project_root()
    return Settings(
        contact_email=os.environ.get("STEAM_XLING_CONTACT_EMAIL", "unset@example.invalid"),
        db_path=Path(os.environ.get("STEAM_XLING_DB_PATH", root / "data" / "steam_xling.sqlite")),
        raw_dir=Path(os.environ.get("STEAM_XLING_RAW_DIR", root / "data" / "raw")),
        export_dir=Path(os.environ.get("STEAM_XLING_EXPORT_DIR", root / "data" / "exports")),
        twitch_client_id=os.environ.get("TWITCH_CLIENT_ID") or None,
        twitch_client_secret=os.environ.get("TWITCH_CLIENT_SECRET") or None,
        opencritic_rapidapi_key=os.environ.get("OPENCRITIC_RAPIDAPI_KEY") or None,
        opencritic_rapidapi_host=os.environ.get(
            "OPENCRITIC_RAPIDAPI_HOST", "opencritic-api.p.rapidapi.com"
        ),
        steamid_hmac_salt=os.environ.get("STEAMID_HMAC_SALT") or None,
    )
