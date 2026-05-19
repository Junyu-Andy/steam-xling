"""Phase 8 (§13) burst detection — rolling z-score over daily negative-review counts."""

from __future__ import annotations

import polars as pl


def daily_counts(
    reviews: pl.DataFrame,
    *,
    language: str = "schinese",
    only_negative: bool = True,
) -> pl.DataFrame:
    """Aggregate review-level data into a daily series per app_id."""
    if reviews.is_empty():
        return pl.DataFrame()

    df = reviews.filter(pl.col("language") == language)
    if only_negative:
        # sqlite stores BOOLEAN as 0/1 Int; coerce so filter works on either.
        df = df.filter(pl.col("voted_up").cast(pl.Boolean).not_())
    if df.is_empty():
        return pl.DataFrame()

    return (
        df.with_columns(
            date=pl.from_epoch("timestamp_created", time_unit="s").cast(pl.Date),
        )
        .group_by(["app_id", "date"])
        .agg(
            pl.len().alias("n"),
            pl.col("author_playtime_at_review").median().alias("median_playtime"),
        )
        .sort(["app_id", "date"])
    )


def detect_bursts(
    daily: pl.DataFrame,
    *,
    window: int = 7,
    z_threshold: float = 3.0,
    min_count: int = 5,
) -> pl.DataFrame:
    """Flag days where daily count exceeds z_threshold * std above a trailing-window mean.

    `min_count` filters out trivially small bursts (e.g. 2 reviews vs a 0-baseline).
    """
    if daily.is_empty():
        return daily

    return (
        daily.sort(["app_id", "date"])
        .with_columns(
            rolling_mean=pl.col("n")
            .shift(1)
            .rolling_mean(window_size=window, min_samples=3)
            .over("app_id"),
            rolling_std=pl.col("n")
            .shift(1)
            .rolling_std(window_size=window, min_samples=3)
            .over("app_id"),
        )
        .with_columns(
            z=(pl.col("n") - pl.col("rolling_mean"))
            / pl.when(pl.col("rolling_std") > 0).then(pl.col("rolling_std")).otherwise(None)
        )
        .with_columns(
            is_burst=(pl.col("z") > z_threshold) & (pl.col("n") >= min_count),
        )
    )
