"""Steam `appreviews` client with cursor pagination + raw-first dump (SPEC §4)."""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from pydantic import BaseModel, Field, ValidationError
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

from steam_xling.config import (
    HTTP_BACKOFF_INITIAL_SECONDS,
    HTTP_MAX_RETRIES,
    HTTP_TIMEOUT_SECONDS,
    SCRAPE_LANGUAGES,
    STEAM_RATE_BUDGET,
    STEAM_RATE_WINDOW_SECONDS,
    Settings,
    get_settings,
)
from steam_xling.scrape.rate_limiter import TokenBucket

REVIEWS_URL_TEMPLATE = "https://store.steampowered.com/appreviews/{app_id}"


class QuerySummary(BaseModel):
    """The aggregate counts the API returns alongside reviews. Used for Tier 2 light scrape."""

    num_reviews: int | None = None
    review_score: int | None = None
    review_score_desc: str | None = None
    total_positive: int | None = None
    total_negative: int | None = None
    total_reviews: int | None = None


class Author(BaseModel):
    steamid: str
    num_games_owned: int | None = None
    num_reviews: int | None = None
    playtime_forever: int | None = None
    playtime_at_review: int | None = None
    playtime_last_two_weeks: int | None = None
    last_played: int | None = None


class RawReview(BaseModel):
    """Schema for a single review element from the Steam API response (SPEC §4.2)."""

    recommendationid: str | int
    language: str
    review: str = ""
    timestamp_created: int
    timestamp_updated: int | None = None
    voted_up: bool
    votes_up: int | None = None
    votes_funny: int | None = None
    weighted_vote_score: float | str | None = None
    comment_count: int | None = None
    steam_purchase: bool | None = None
    received_for_free: bool | None = None
    written_during_early_access: bool | None = None
    primarily_steam_deck: bool | None = None
    author: Author
    developer_response: str | None = None
    timestamp_dev_responded: int | None = None


class AppReviewsResponse(BaseModel):
    success: int
    query_summary: QuerySummary = Field(default_factory=QuerySummary)
    reviews: list[RawReview] = Field(default_factory=list)
    cursor: str | None = None


@dataclass(frozen=True)
class Page:
    """One page of results returned by the client."""

    app_id: int
    language: str
    page_index: int
    cursor_used: str
    next_cursor: str | None
    raw_path: Path
    parsed: AppReviewsResponse


class SteamReviewsClient:
    """Thin client around the public appreviews endpoint.

    Responsibilities:
      * inject rate limit + User-Agent on every call
      * dump raw JSON to disk BEFORE parsing (raw-first principle, SPEC §4.3)
      * parse + validate with Pydantic
      * detect cursor exhaustion
      * back off on 429 / transient HTTP errors
    """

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

    # --- low level ---------------------------------------------------------

    @retry(
        retry=retry_if_exception_type((httpx.HTTPError,)),
        stop=stop_after_attempt(HTTP_MAX_RETRIES),
        wait=wait_exponential(multiplier=HTTP_BACKOFF_INITIAL_SECONDS, max=600),
        reraise=True,
    )
    def _get(self, url: str, params: dict[str, Any]) -> httpx.Response:
        self.rate_limiter.acquire()
        resp = self._client.get(url, params=params)
        # Steam returns 200 with success=0 on rate limit too — but 429 is real.
        if resp.status_code in (429, 500, 502, 503, 504):
            raise httpx.HTTPStatusError(
                f"steam reviews returned {resp.status_code}",
                request=resp.request,
                response=resp,
            )
        resp.raise_for_status()
        return resp

    # --- public ------------------------------------------------------------

    def fetch_summary(self, app_id: int, language: str) -> QuerySummary:
        """Single request, no pagination — returns just `query_summary`.

        Used for Tier 2 light scrape (SPEC §4.5: `make scrape-tier2 --light`).
        """
        params = self._params(language=language, cursor="*", num_per_page=0)
        resp = self._get(REVIEWS_URL_TEMPLATE.format(app_id=app_id), params)
        payload = resp.json()
        parsed = AppReviewsResponse.model_validate(payload)
        return parsed.query_summary

    def iter_pages(
        self,
        app_id: int,
        language: str,
        *,
        start_cursor: str = "*",
        page_index_start: int = 0,
        num_per_page: int = 100,
    ) -> Iterator[Page]:
        """Yield pages until cursor exhaustion.

        Termination conditions (SPEC §4.1):
          1. response returns 0 reviews, OR
          2. echoed cursor stops changing (Steam quirk on the final page).
        """
        cursor = start_cursor
        page_index = page_index_start
        seen_cursors: set[str] = set()

        while True:
            raw_path = self._dump_raw_pre(app_id, language, page_index)
            params = self._params(language=language, cursor=cursor, num_per_page=num_per_page)
            resp = self._get(REVIEWS_URL_TEMPLATE.format(app_id=app_id), params)

            text = resp.text
            raw_path.write_text(text, encoding="utf-8")

            try:
                parsed = AppReviewsResponse.model_validate_json(text)
            except ValidationError as e:
                raise RuntimeError(
                    f"appreviews payload failed validation for app={app_id} "
                    f"lang={language} page={page_index}: {e}"
                ) from e

            yield Page(
                app_id=app_id,
                language=language,
                page_index=page_index,
                cursor_used=cursor,
                next_cursor=parsed.cursor,
                raw_path=raw_path,
                parsed=parsed,
            )

            if not parsed.reviews:
                return
            if parsed.cursor is None:
                return
            if parsed.cursor in seen_cursors:
                # Steam echoed the same cursor back — we're done.
                return
            seen_cursors.add(parsed.cursor)
            cursor = parsed.cursor
            page_index += 1

    # --- helpers -----------------------------------------------------------

    @staticmethod
    def _params(language: str, cursor: str, num_per_page: int) -> dict[str, Any]:
        return {
            "json": 1,
            "language": language,
            "filter": "recent",  # MUST be 'recent' to fully paginate (SPEC §4.1)
            "num_per_page": num_per_page,
            "cursor": cursor,
            "purchase_type": "all",
            "review_type": "all",
            "day_range": "",
        }

    def _dump_raw_pre(self, app_id: int, language: str, page_index: int) -> Path:
        """Create the raw-JSON path and ensure parent dir exists.

        We write the file AFTER the response arrives, but compute the path here
        so the caller has a stable provenance string per page.
        """
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        d = self.settings.raw_dir / "reviews" / str(app_id) / language
        d.mkdir(parents=True, exist_ok=True)
        return d / f"page_{page_index:05d}_{ts}.json"


def review_to_db_row(
    raw: RawReview, app_id: int, raw_payload_path: Path, fetched_at: datetime
) -> dict[str, Any]:
    """Flatten a RawReview into the kwargs for a `store.db.Review` row."""
    wvs: float | None
    if raw.weighted_vote_score in (None, ""):
        wvs = None
    else:
        try:
            wvs = float(raw.weighted_vote_score)  # type: ignore[arg-type]
        except (TypeError, ValueError):
            wvs = None

    return {
        "review_id": int(raw.recommendationid),
        "app_id": app_id,
        "language": raw.language,
        "voted_up": raw.voted_up,
        "timestamp_created": raw.timestamp_created,
        "timestamp_updated": raw.timestamp_updated,
        "votes_up": raw.votes_up,
        "votes_funny": raw.votes_funny,
        "weighted_vote_score": wvs,
        "comment_count": raw.comment_count,
        "steam_purchase": raw.steam_purchase,
        "received_for_free": raw.received_for_free,
        "written_during_early_access": raw.written_during_early_access,
        "primarily_steam_deck": raw.primarily_steam_deck,
        "author_steamid": raw.author.steamid,
        "author_num_games_owned": raw.author.num_games_owned,
        "author_num_reviews": raw.author.num_reviews,
        "author_playtime_forever": raw.author.playtime_forever,
        "author_playtime_at_review": raw.author.playtime_at_review,
        "author_playtime_last_two_weeks": raw.author.playtime_last_two_weeks,
        "author_last_played": raw.author.last_played,
        "review_text": raw.review,
        "developer_response": raw.developer_response,
        "timestamp_dev_responded": raw.timestamp_dev_responded,
        "fetched_at": fetched_at,
        "raw_payload_path": str(raw_payload_path),
    }


# Public so callers don't have to reach into config to learn the list.
__all__ = [
    "SCRAPE_LANGUAGES",
    "AppReviewsResponse",
    "Page",
    "QuerySummary",
    "RawReview",
    "SteamReviewsClient",
    "review_to_db_row",
]
