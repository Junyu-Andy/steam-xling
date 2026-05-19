from __future__ import annotations

from datetime import datetime
from pathlib import Path

import httpx
import pytest

from steam_xling.config import get_settings
from steam_xling.scrape.rate_limiter import TokenBucket
from steam_xling.scrape.steam_reviews import (
    AppReviewsResponse,
    SteamReviewsClient,
    review_to_db_row,
)


def _make_review(rid: int, lang: str = "english", voted_up: bool = True) -> dict:
    return {
        "recommendationid": str(rid),
        "language": lang,
        "review": f"r{rid}",
        "timestamp_created": 1_700_000_000 + rid,
        "timestamp_updated": 1_700_000_000 + rid,
        "voted_up": voted_up,
        "votes_up": 1,
        "votes_funny": 0,
        "weighted_vote_score": "0.5",
        "comment_count": 0,
        "steam_purchase": True,
        "received_for_free": False,
        "written_during_early_access": False,
        "primarily_steam_deck": False,
        "author": {
            "steamid": "7656119" + str(rid).zfill(10),
            "num_games_owned": 100,
            "num_reviews": 5,
            "playtime_forever": 1234,
            "playtime_at_review": 1000,
            "playtime_last_two_weeks": 30,
            "last_played": 1_700_000_000,
        },
    }


def _make_response(reviews: list[dict], cursor: str | None = None) -> dict:
    return {
        "success": 1,
        "query_summary": {
            "num_reviews": len(reviews),
            "review_score": 8,
            "review_score_desc": "Very Positive",
            "total_positive": sum(1 for r in reviews if r["voted_up"]),
            "total_negative": sum(1 for r in reviews if not r["voted_up"]),
            "total_reviews": len(reviews),
        },
        "reviews": reviews,
        "cursor": cursor,
    }


def test_pydantic_parses_realistic_payload() -> None:
    payload = _make_response([_make_review(1), _make_review(2, voted_up=False)], cursor="abc")
    parsed = AppReviewsResponse.model_validate(payload)
    assert parsed.success == 1
    assert len(parsed.reviews) == 2
    assert parsed.cursor == "abc"
    assert parsed.query_summary.total_negative == 1


def test_pagination_stops_on_empty_page(isolated_env: Path) -> None:
    pages: list[dict] = [
        _make_response([_make_review(1), _make_review(2)], cursor="c1"),
        _make_response([_make_review(3)], cursor="c2"),
        _make_response([], cursor="c2"),  # empty -> terminate
    ]
    seen_cursors: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen_cursors.append(request.url.params["cursor"])
        return httpx.Response(200, json=pages.pop(0))

    transport = httpx.MockTransport(handler)
    http = httpx.Client(transport=transport)
    cli = SteamReviewsClient(
        settings=get_settings(),
        client=http,
        rate_limiter=TokenBucket(budget=100, window_seconds=60),
    )

    collected = list(cli.iter_pages(app_id=999, language="english"))
    assert [p.page_index for p in collected] == [0, 1, 2]
    assert seen_cursors == ["*", "c1", "c2"]
    # raw payloads were dumped
    for p in collected:
        assert p.raw_path.exists()


def test_pagination_stops_on_repeated_cursor(isolated_env: Path) -> None:
    pages: list[dict] = [
        _make_response([_make_review(1)], cursor="c1"),
        _make_response([_make_review(2)], cursor="c1"),  # cursor didn't advance -> stop
    ]

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=pages.pop(0))

    cli = SteamReviewsClient(
        settings=get_settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        rate_limiter=TokenBucket(budget=100, window_seconds=60),
    )
    collected = list(cli.iter_pages(app_id=999, language="english"))
    assert len(collected) == 2


def test_429_triggers_retry_then_succeeds(
    isolated_env: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Make tenacity sleep instantly so the test is fast.
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda *_: None)

    state = {"calls": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        state["calls"] += 1
        if state["calls"] == 1:
            return httpx.Response(429)
        return httpx.Response(200, json=_make_response([_make_review(1)], cursor=None))

    cli = SteamReviewsClient(
        settings=get_settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        rate_limiter=TokenBucket(budget=100, window_seconds=60),
    )
    pages = list(cli.iter_pages(app_id=42, language="english"))
    assert state["calls"] == 2
    assert len(pages) == 1


def test_review_to_db_row_flattens_author(isolated_env: Path) -> None:
    payload = _make_review(7)
    from steam_xling.scrape.steam_reviews import RawReview

    raw = RawReview.model_validate(payload)
    row = review_to_db_row(
        raw, app_id=10, raw_payload_path=Path("/tmp/x.json"), fetched_at=datetime.utcnow()
    )
    assert row["review_id"] == 7
    assert row["app_id"] == 10
    assert row["author_steamid"].startswith("7656119")
    assert row["raw_payload_path"] == "/tmp/x.json"
    assert isinstance(row["weighted_vote_score"], float)
