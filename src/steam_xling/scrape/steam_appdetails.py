"""Steam `appdetails` client (SPEC §5.1).

Pulls per-region pricing (US / CN / HK) and parses out language flags from the
HTML-formatted `supported_languages` field.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from steam_xling.config import (
    HTTP_BACKOFF_INITIAL_SECONDS,
    HTTP_MAX_RETRIES,
    HTTP_TIMEOUT_SECONDS,
    STEAM_RATE_BUDGET,
    STEAM_RATE_WINDOW_SECONDS,
    Settings,
    get_settings,
)
from steam_xling.scrape.rate_limiter import TokenBucket

APPDETAILS_URL = "https://store.steampowered.com/api/appdetails"


@dataclass(frozen=True)
class AppDetailsRow:
    """Flattened appdetails record matching `store.db.Game` columns we control."""

    app_id: int
    name: str
    type: str | None
    release_date_iso: date | None
    developer: str | None
    publisher: str | None
    genres: str | None
    categories: str | None
    supported_languages_raw: str | None
    has_schinese: bool | None
    has_tchinese: bool | None
    has_english: bool | None
    has_japanese: bool | None
    has_korean: bool | None
    required_age: int | None
    controller_support: str | None
    is_free: bool | None
    price_us_cents: int | None
    price_cn_fen: int | None
    price_hk_cents: int | None
    recommendations_total: int | None
    metacritic_score: int | None
    fetched_at: datetime


class SteamAppDetailsClient:
    def __init__(
        self,
        settings: Settings | None = None,
        client: httpx.Client | None = None,
        rate_limiter: TokenBucket | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.rate_limiter = rate_limiter or TokenBucket(
            budget=STEAM_RATE_BUDGET, window_seconds=STEAM_RATE_WINDOW_SECONDS
        )
        self._client = client or httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS,
            headers={"User-Agent": self.settings.user_agent},
        )

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(HTTP_MAX_RETRIES),
        wait=wait_exponential(multiplier=HTTP_BACKOFF_INITIAL_SECONDS, max=600),
        reraise=True,
    )
    def _get(self, params: dict[str, Any]) -> httpx.Response:
        self.rate_limiter.acquire()
        resp = self._client.get(APPDETAILS_URL, params=params)
        if resp.status_code in (429, 500, 502, 503, 504):
            raise httpx.HTTPStatusError(
                f"appdetails returned {resp.status_code}", request=resp.request, response=resp
            )
        resp.raise_for_status()
        return resp

    def fetch_raw(self, app_id: int, cc: str = "us", lang: str = "en") -> dict[str, Any]:
        resp = self._get({"appids": app_id, "cc": cc, "l": lang})
        payload: dict[str, Any] = resp.json()
        self._dump_raw(app_id, cc, payload)
        return payload

    def fetch_row(self, app_id: int) -> AppDetailsRow | None:
        """Pull US + CN + HK in sequence, merge into a single row.

        Returns None if Steam reports `success: false` (delisted, region-locked, etc.).
        """
        us = self.fetch_raw(app_id, cc="us")
        cn = self.fetch_raw(app_id, cc="cn")
        hk = self.fetch_raw(app_id, cc="hk")
        return parse_appdetails(app_id, us, cn=cn, hk=hk)

    def _dump_raw(self, app_id: int, cc: str, payload: dict[str, Any]) -> Path:
        d = self.settings.raw_dir / "appdetails" / str(app_id)
        d.mkdir(parents=True, exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        p = d / f"{cc}_{ts}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return p


# --- parsers -----------------------------------------------------------------

_LANG_FLAGS = {
    "has_schinese": ("simplified chinese", "schinese"),
    "has_tchinese": ("traditional chinese", "tchinese"),
    "has_english": ("english",),
    "has_japanese": ("japanese",),
    "has_korean": ("korean", "koreana"),
}


def parse_supported_languages(raw_html: str | None) -> dict[str, bool]:
    """Steam returns the language list as an HTML string with `<strong>*</strong>` for full audio.

    We only care presence/absence per language.
    """
    flags: dict[str, bool] = dict.fromkeys(_LANG_FLAGS, False)
    if not raw_html:
        return flags
    haystack = re.sub(r"<[^>]+>", " ", raw_html).lower()
    for key, needles in _LANG_FLAGS.items():
        flags[key] = any(n in haystack for n in needles)
    return flags


def _parse_release_date(blob: dict[str, Any] | None) -> date | None:
    if not blob:
        return None
    raw = blob.get("date")
    if not raw:
        return None
    # Steam emits dates like "12 Sep, 2024" or "Sep 12, 2024" or "2024".
    for fmt in ("%d %b, %Y", "%b %d, %Y", "%Y-%m-%d", "%Y"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


def _csv(items: list[dict[str, Any]] | None, key: str = "description") -> str | None:
    if not items:
        return None
    return ", ".join(str(i.get(key, "")).strip() for i in items if i.get(key))


def _price_cents(price_overview: dict[str, Any] | None) -> int | None:
    if not price_overview:
        return None
    val = price_overview.get("initial")
    return int(val) if val is not None else None


def parse_appdetails(
    app_id: int,
    us_payload: dict[str, Any],
    *,
    cn: dict[str, Any] | None = None,
    hk: dict[str, Any] | None = None,
) -> AppDetailsRow | None:
    key = str(app_id)
    if key not in us_payload or not us_payload[key].get("success"):
        return None
    data = us_payload[key]["data"]

    cn_data = (
        (cn or {}).get(key, {}).get("data")
        if cn and (cn or {}).get(key, {}).get("success")
        else None
    )
    hk_data = (
        (hk or {}).get(key, {}).get("data")
        if hk and (hk or {}).get(key, {}).get("success")
        else None
    )

    langs = parse_supported_languages(data.get("supported_languages"))

    devs = data.get("developers") or []
    pubs = data.get("publishers") or []

    return AppDetailsRow(
        app_id=app_id,
        name=str(data.get("name", "")),
        type=data.get("type"),
        release_date_iso=_parse_release_date(data.get("release_date")),
        developer=", ".join(devs) if devs else None,
        publisher=", ".join(pubs) if pubs else None,
        genres=_csv(data.get("genres")),
        categories=_csv(data.get("categories")),
        supported_languages_raw=data.get("supported_languages"),
        has_schinese=langs["has_schinese"],
        has_tchinese=langs["has_tchinese"],
        has_english=langs["has_english"],
        has_japanese=langs["has_japanese"],
        has_korean=langs["has_korean"],
        required_age=int(data["required_age"])
        if isinstance(data.get("required_age"), int)
        else None,
        controller_support=data.get("controller_support"),
        is_free=data.get("is_free"),
        price_us_cents=_price_cents(data.get("price_overview")),
        price_cn_fen=_price_cents(cn_data.get("price_overview")) if cn_data else None,
        price_hk_cents=_price_cents(hk_data.get("price_overview")) if hk_data else None,
        recommendations_total=(data.get("recommendations") or {}).get("total"),
        metacritic_score=(data.get("metacritic") or {}).get("score"),
        fetched_at=datetime.utcnow(),
    )
