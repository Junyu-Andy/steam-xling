"""Build an analysis pack against the smoke-test fixtures.

Useful when you want to wire up the notebook / analysis layer without paying
the time + bandwidth cost of a real Steam scrape. Writes to
`data/exports/pack_mock_<utc>/` by default.

Run from the repo root:
    python scripts/build_mock_pack.py [--out PATH]
"""

from __future__ import annotations

import argparse
from datetime import date, datetime
from pathlib import Path

import httpx
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from steam_xling.config import get_settings
from steam_xling.scrape.orchestrator import scrape_app
from steam_xling.scrape.rate_limiter import TokenBucket
from steam_xling.scrape.steam_reviews import SteamReviewsClient
from steam_xling.store.db import Game, Universe, init_db, session_scope
from steam_xling.store.parquet_export import export_pack


def _review(rid: int, lang: str, voted_up: bool, ts_offset: int) -> dict:
    return {
        "recommendationid": str(rid),
        "language": lang,
        "review": ("Great game!" if voted_up else "Disappointing.") * 5,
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
            "playtime_forever": 6000,
            "playtime_at_review": 5000,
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path, default=None, help="Override pack output dir.")
    args = parser.parse_args()

    init_db()
    now = datetime.utcnow()
    # 3 games x 2 languages, with a deliberately asymmetric en-vs-zh split so
    # the wide table actually shows a gap.
    fixtures: dict[tuple[int, str], list[dict]] = {}
    rid = 1
    for app_id, en_pos, zh_pos in [(100, 9, 5), (200, 8, 7), (300, 7, 4)]:
        for lang, pos in [("english", en_pos), ("schinese", zh_pos)]:
            reviews = []
            for i in range(10):
                reviews.append(_review(rid, lang, voted_up=(i < pos), ts_offset=i * 86_400))
                rid += 1
            fixtures[(app_id, lang)] = [_page(reviews, "c1"), _page([], "c1")]

    with session_scope() as s:
        for app_id in (100, 200, 300):
            s.execute(
                sqlite_insert(Universe)
                .values(app_id=app_id, tier="tier1", rationale_tag="mock", discovered_at=now)
                .on_conflict_do_nothing(index_elements=["app_id"])
            )
            s.execute(
                sqlite_insert(Game)
                .values(
                    app_id=app_id,
                    name=f"Mock Game {app_id}",
                    release_date_iso=date(2024, 1, 1),
                    fetched_at=now,
                    genres="Action, RPG",
                )
                .on_conflict_do_nothing(index_elements=["app_id"])
            )

    counts: dict[tuple[int, str], int] = {k: 0 for k in fixtures}

    def handler(request: httpx.Request) -> httpx.Response:
        app_id = int(request.url.path.rstrip("/").split("/")[-1])
        lang = request.url.params["language"]
        key = (app_id, lang)
        idx = counts[key]
        counts[key] += 1
        return httpx.Response(200, json=fixtures[key][idx])

    client = SteamReviewsClient(
        settings=get_settings(),
        client=httpx.Client(transport=httpx.MockTransport(handler)),
        rate_limiter=TokenBucket(budget=1000, window_seconds=60),
    )

    for app_id in (100, 200, 300):
        scrape_app(app_id, languages=("english", "schinese"), client=client)

    pack_dir = export_pack(args.out)
    print(f"mock pack written: {pack_dir}")


if __name__ == "__main__":
    main()
