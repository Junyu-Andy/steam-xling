from __future__ import annotations

from datetime import date, datetime
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from steam_xling.pack.snapshots import compute_snapshots
from steam_xling.store.db import Game, Review, Universe, init_db, session_scope


def _seed(app_id: int = 1, release: date = date(2024, 1, 1)) -> None:
    with session_scope() as s:
        s.execute(
            sqlite_insert(Universe).values(
                app_id=app_id,
                tier="tier1",
                rationale_tag="test",
                discovered_at=datetime.utcnow(),
            )
        )
        s.execute(
            sqlite_insert(Game).values(
                app_id=app_id,
                name=f"app_{app_id}",
                release_date_iso=release,
                fetched_at=datetime.utcnow(),
            )
        )

    release_ts = int(datetime(release.year, release.month, release.day).timestamp())
    rows = [
        # 3 english reviews in first 7 days: 2 positive, 1 negative -> 66.7%
        ("english", True, release_ts + 86_400),
        ("english", True, release_ts + 86_400 * 3),
        ("english", False, release_ts + 86_400 * 5),
        # 1 english review at day 100 (in T+365d, not T+90d)
        ("english", True, release_ts + 86_400 * 100),
        # schinese: all negative in first 7 days
        ("schinese", False, release_ts + 3600),
        ("schinese", False, release_ts + 7200),
    ]
    with session_scope() as s:
        for i, (lang, voted, ts) in enumerate(rows, start=1):
            s.execute(
                sqlite_insert(Review).values(
                    review_id=i,
                    app_id=app_id,
                    language=lang,
                    voted_up=voted,
                    timestamp_created=ts,
                    weighted_vote_score=0.5,
                    fetched_at=datetime.utcnow(),
                    raw_payload_path="/tmp/none.json",
                )
            )


def test_snapshots_windows(isolated_env: Path) -> None:
    init_db()
    _seed()
    import polars as pl

    from steam_xling.config import get_settings

    engine = create_engine(f"sqlite:///{get_settings().db_path}", future=True)
    df = compute_snapshots(engine)

    def row(lang: str, window: str) -> dict:
        sub = df.filter((pl.col("language") == lang) & (pl.col("window_label") == window))
        assert sub.height == 1, f"expected single row for {lang}/{window}, got {sub.height}"
        return sub.to_dicts()[0]

    en_7d = row("english", "T+7d")
    assert en_7d["n_reviews"] == 3
    assert en_7d["n_positive"] == 2
    assert abs(en_7d["positive_rate"] - 2 / 3) < 1e-6

    en_90d = row("english", "T+90d")
    # day-100 review NOT included
    assert en_90d["n_reviews"] == 3

    en_365d = row("english", "T+365d")
    assert en_365d["n_reviews"] == 4

    zh_7d = row("schinese", "T+7d")
    assert zh_7d["n_positive"] == 0
    assert zh_7d["positive_rate"] == 0.0
