"""End-to-end smoke pipeline against mocked Steam fixtures (SPEC §10).

Three small games, two languages each, ~10 reviews per game. Validates the
discover->scrape->pack flow finishes and produces the expected row counts.
Marked with @pytest.mark.smoke so it can run via `make smoke`.
"""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from steam_xling.config import get_settings
from steam_xling.scrape.orchestrator import scrape_app
from steam_xling.scrape.rate_limiter import TokenBucket
from steam_xling.scrape.steam_reviews import SteamReviewsClient
from steam_xling.store.db import (
    Game,
    Review,
    Universe,
    init_db,
    session_scope,
)
from steam_xling.store.parquet_export import export_pack


def _review(rid: int, lang: str, voted_up: bool, ts_offset: int) -> dict:
    return {
        "recommendationid": str(rid),
        "language": lang,
        "review": f"review-{rid}",
        "timestamp_created": 1_700_000_000 + ts_offset,
        "timestamp_updated": 1_700_000_000 + ts_offset,
        "voted_up": voted_up,
        "votes_up": 0,
        "votes_funny": 0,
        "weighted_vote_score": "0.4",
        "comment_count": 0,
        "steam_purchase": True,
        "received_for_free": False,
        "written_during_early_access": False,
        "primarily_steam_deck": False,
        "author": {
            "steamid": f"7656119{rid:010d}",
            "num_games_owned": 50,
            "num_reviews": 3,
            "playtime_forever": 100,
            "playtime_at_review": 90,
            "playtime_last_two_weeks": 0,
            "last_played": 1_700_000_000,
        },
    }


def _page(reviews: list[dict], cursor: str | None) -> dict:
    return {
        "success": 1,
        "query_summary": {
            "num_reviews": len(reviews),
            "total_positive": sum(1 for r in reviews if r["voted_up"]),
            "total_negative": sum(1 for r in reviews if not r["voted_up"]),
            "total_reviews": len(reviews),
            "review_score": 7,
            "review_score_desc": "Mostly Positive",
        },
        "reviews": reviews,
        "cursor": cursor,
    }


def _build_fixtures() -> dict[tuple[int, str], list[dict]]:
    """3 games x 2 languages, ~5 reviews each, paginated as [page1, empty]."""
    fixtures: dict[tuple[int, str], list[dict]] = {}
    rid = 1
    for app_id in (100, 200, 300):
        for lang in ("english", "schinese"):
            reviews = [
                _review(rid + i, lang, voted_up=(i % 3 != 0), ts_offset=i * 86_400)
                for i in range(5)
            ]
            rid += 5
            fixtures[(app_id, lang)] = [_page(reviews, "c1"), _page([], "c1")]
    return fixtures


@pytest.mark.smoke
def test_smoke_pipeline_end_to_end(isolated_env: Path) -> None:
    init_db()

    # Seed universe + games directly (skipping discover, which would hit SteamSpy).
    now = datetime.utcnow()
    with session_scope() as s:
        for app_id in (100, 200, 300):
            s.execute(
                sqlite_insert(Universe).values(
                    app_id=app_id, tier="tier1", rationale_tag="smoke", discovered_at=now
                )
            )
            s.execute(
                sqlite_insert(Game).values(
                    app_id=app_id,
                    name=f"smoke-{app_id}",
                    release_date_iso=date(2023, 1, 1),
                    fetched_at=now,
                )
            )

    fixtures = _build_fixtures()
    call_counts: dict[tuple[int, str], int] = {k: 0 for k in fixtures}

    def handler(request: httpx.Request) -> httpx.Response:
        app_id = int(request.url.path.split("/")[-1])
        lang = request.url.params["language"]
        key = (app_id, lang)
        idx = call_counts[key]
        call_counts[key] += 1
        return httpx.Response(200, json=fixtures[key][idx])

    client = SteamReviewsClient(
        settings=get_settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        rate_limiter=TokenBucket(budget=1000, window_seconds=60),
    )

    for app_id in (100, 200, 300):
        scrape_app(app_id, languages=("english", "schinese"), client=client)

    # Validate row counts.
    with session_scope() as s:
        all_rows = list(s.execute(select(Review.app_id, Review.language, Review.voted_up)))
    assert len(all_rows) == 3 * 2 * 5

    # Pack writes a parquet bundle.
    pack_dir = export_pack()
    assert pack_dir.exists()
    assert (pack_dir / "manifest.json").exists()
    assert (pack_dir / "reviews_tier1.parquet").exists()
    assert (pack_dir / "snapshots.parquet").exists()
