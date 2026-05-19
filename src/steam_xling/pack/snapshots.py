"""T+7/30/90/365d snapshot windows per (game, language) (SPEC §7)."""

from __future__ import annotations

from datetime import date, datetime, timedelta

import polars as pl
from sqlalchemy.engine import Engine

WINDOWS: tuple[tuple[str, timedelta | None], ...] = (
    ("T+7d", timedelta(days=7)),
    ("T+14d", timedelta(days=14)),
    ("T+30d", timedelta(days=30)),
    ("T+90d", timedelta(days=90)),
    ("T+180d", timedelta(days=180)),
    ("T+365d", timedelta(days=365)),
    ("all_time", None),
)


def _release_ts(release: date | datetime | str | None) -> int | None:
    if release is None:
        return None
    if isinstance(release, str):
        try:
            release = date.fromisoformat(release)
        except ValueError:
            return None
    if isinstance(release, datetime):
        release = release.date()
    return int(datetime(release.year, release.month, release.day).timestamp())


def compute_snapshots(engine: Engine) -> pl.DataFrame:
    """Compute per (app_id, language, window) aggregates from `reviews` + `games`.

    Schema per SPEC §7:
      app_id, language, window_label, window_end_ts,
      n_reviews, n_positive, n_negative, positive_rate,
      median_playtime_minutes, mean_weighted_vote_score
    """
    games = pl.read_database(query="SELECT app_id, release_date_iso FROM games", connection=engine)
    reviews = pl.read_database(
        query=(
            "SELECT app_id, language, voted_up, timestamp_created, "
            "author_playtime_at_review, weighted_vote_score FROM reviews"
        ),
        connection=engine,
    )

    if reviews.height == 0:
        return _empty_snapshots()

    out_rows = []
    games_dict = {
        row["app_id"]: _release_ts(row["release_date_iso"]) for row in games.iter_rows(named=True)
    }

    grouped = reviews.group_by(["app_id", "language"]).agg(pl.all())

    for grp in grouped.iter_rows(named=True):
        app_id = grp["app_id"]
        lang = grp["language"]
        release_ts = games_dict.get(app_id)
        if release_ts is None:
            continue

        voted_up = grp["voted_up"]
        ts_created = grp["timestamp_created"]
        playtime = grp["author_playtime_at_review"]
        wvs = grp["weighted_vote_score"]

        for label, delta in WINDOWS:
            if delta is None:
                end_ts = None
                mask = [True] * len(ts_created)
            else:
                end_ts = release_ts + int(delta.total_seconds())
                mask = [t <= end_ts and t >= release_ts for t in ts_created]
            n = sum(mask)
            if n == 0:
                continue
            up = [v for v, m in zip(voted_up, mask, strict=True) if m]
            n_pos = sum(1 for v in up if v)
            n_neg = n - n_pos
            pt_vals = sorted(p for p, m in zip(playtime, mask, strict=True) if m and p is not None)
            median_pt = pt_vals[len(pt_vals) // 2] if pt_vals else None
            wvs_vals = [w for w, m in zip(wvs, mask, strict=True) if m and w is not None]
            mean_wvs = sum(wvs_vals) / len(wvs_vals) if wvs_vals else None

            out_rows.append(
                {
                    "app_id": app_id,
                    "language": lang,
                    "window_label": label,
                    "window_end_ts": end_ts,
                    "n_reviews": n,
                    "n_positive": n_pos,
                    "n_negative": n_neg,
                    "positive_rate": n_pos / n,
                    "median_playtime_minutes": median_pt,
                    "mean_weighted_vote_score": mean_wvs,
                }
            )

    if not out_rows:
        return _empty_snapshots()
    return pl.DataFrame(out_rows)


def _empty_snapshots() -> pl.DataFrame:
    return pl.DataFrame(
        schema={
            "app_id": pl.Int64,
            "language": pl.Utf8,
            "window_label": pl.Utf8,
            "window_end_ts": pl.Int64,
            "n_reviews": pl.Int64,
            "n_positive": pl.Int64,
            "n_negative": pl.Int64,
            "positive_rate": pl.Float64,
            "median_playtime_minutes": pl.Int64,
            "mean_weighted_vote_score": pl.Float64,
        }
    )
