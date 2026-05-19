"""SteamSpy `all` endpoint client.

SteamSpy is rate-limited at 1 req/sec per IP for the `all` endpoint and paginates
via `page=` (0..N). We pull until a page comes back empty.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from steam_xling.config import (
    HTTP_BACKOFF_INITIAL_SECONDS,
    HTTP_MAX_RETRIES,
    HTTP_TIMEOUT_SECONDS,
    Settings,
    get_settings,
)

STEAMSPY_URL = "https://steamspy.com/api.php"


class SteamSpyClient:
    def __init__(
        self, settings: Settings | None = None, client: httpx.Client | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client or httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS,
            headers={"User-Agent": self.settings.user_agent},
        )
        self._last_call: float = 0.0
        self._min_gap_seconds = 1.0  # SteamSpy policy

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(HTTP_MAX_RETRIES),
        wait=wait_exponential(multiplier=HTTP_BACKOFF_INITIAL_SECONDS, max=600),
        reraise=True,
    )
    def _get(self, params: dict[str, Any]) -> dict[str, Any]:
        gap = time.monotonic() - self._last_call
        if gap < self._min_gap_seconds:
            time.sleep(self._min_gap_seconds - gap)
        resp = self._client.get(STEAMSPY_URL, params=params)
        self._last_call = time.monotonic()
        resp.raise_for_status()
        body: dict[str, Any] = resp.json()
        return body

    def iter_all(self) -> Iterator[dict[str, Any]]:
        """Yield every game record SteamSpy knows about, page by page.

        Each record has the SteamSpy schema: appid, name, developer, publisher,
        owners (string range like "1,000,000 .. 2,000,000"), score_rank, etc.
        """
        page = 0
        while True:
            payload = self._get({"request": "all", "page": page})
            self._dump_raw(page, payload)
            if not payload:
                return
            for app_id_str, record in payload.items():
                # Some SteamSpy entries use string app_ids; normalize.
                record.setdefault("appid", int(app_id_str))
                yield record
            page += 1

    def fetch_app(self, app_id: int) -> dict[str, Any]:
        return self._get({"request": "appdetails", "appid": app_id})

    def _dump_raw(self, page: int, payload: dict[str, Any]) -> Path:
        d = self.settings.raw_dir / "steamspy"
        d.mkdir(parents=True, exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        p = d / f"all_page_{page:04d}_{ts}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return p


def parse_owner_estimate(owners: str | None) -> int | None:
    """Convert SteamSpy's '1,000,000 .. 2,000,000' style bucket into the lower bound."""
    if not owners:
        return None
    parts = owners.replace(",", "").split("..")
    try:
        lo = int(parts[0].strip())
    except (IndexError, ValueError):
        return None
    return lo
