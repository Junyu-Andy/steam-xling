"""Build the canonical wide table from a parquet pack (ANALYSIS_PLAN §5.1).

One row per app_id. Columns include positive-rate `p_<lang>` for each scraped
language plus a few standard derived columns (`gap_en_zh`, `gap_en_tw`,
`release_year`, etc.).
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import polars as pl


@dataclass(frozen=True)
class Pack:
    """All parquets that `make analysis-pack` emits. Some may be empty."""

    games: pl.DataFrame
    review_aggregates: pl.DataFrame
    reviews_tier1: pl.DataFrame
    snapshots: pl.DataFrame
    steam_language_share: pl.DataFrame


@dataclass(frozen=True)
class WideTable:
    """Per-game analytical table. `df` has one row per app_id."""

    df: pl.DataFrame
    min_reviews: int


def load_pack(pack_dir: Path | str) -> Pack:
    """Read all parquets from a pack directory. Missing files become empty frames."""
    p = Path(pack_dir)
    if not p.exists():
        raise FileNotFoundError(f"pack dir not found: {p}")

    def _read(name: str) -> pl.DataFrame:
        f = p / name
        if not f.exists():
            return pl.DataFrame()
        return pl.read_parquet(f)

    return Pack(
        games=_read("games.parquet"),
        review_aggregates=_read("review_aggregates.parquet"),
        reviews_tier1=_read("reviews_tier1.parquet"),
        snapshots=_read("snapshots.parquet"),
        steam_language_share=_read("steam_language_share.parquet"),
    )


def _per_language_p(
    aggregates: pl.DataFrame,
    reviews: pl.DataFrame,
    *,
    min_reviews: int,
) -> pl.DataFrame:
    """Build a (app_id, language, p) long table from whichever source has data.

    Prefers `review_aggregates` (Tier 2 light scrape) and falls back to
    per-review counts (Tier 1 full scrape). Concatenates when both are present
    so a pack with both tiers shows everything.
    """
    parts: list[pl.DataFrame] = []
    if not aggregates.is_empty():
        agg = aggregates.filter(pl.col("total_reviews") >= min_reviews)
        if "fetched_at" in agg.columns:
            agg = agg.sort("fetched_at").group_by(["app_id", "language"]).last()
        if not agg.is_empty():
            parts.append(
                agg.with_columns(p=pl.col("total_positive") / pl.col("total_reviews")).select(
                    "app_id", "language", "p"
                )
            )
    if not reviews.is_empty():
        derived = (
            reviews.group_by(["app_id", "language"])
            .agg(
                n=pl.len(),
                n_pos=pl.col("voted_up").sum(),
            )
            .filter(pl.col("n") >= min_reviews)
            .with_columns(p=pl.col("n_pos") / pl.col("n"))
            .select("app_id", "language", "p")
        )
        if not derived.is_empty():
            parts.append(derived)
    if not parts:
        return pl.DataFrame()
    combined = pl.concat(parts, how="vertical_relaxed")
    # If a game ends up in both sources, prefer the per-review estimate (last wins).
    return combined.group_by(["app_id", "language"]).last()


def build_wide_table(
    pack: Pack,
    *,
    min_reviews: int = 30,
    languages: tuple[str, ...] = (
        "english",
        "schinese",
        "tchinese",
        "japanese",
        "koreana",
        "russian",
        "german",
    ),
) -> WideTable:
    """Pivot per-language positive rates into one row per game.

    Pulls from `review_aggregates` for Tier 2 light-scraped games and from
    `reviews_tier1` for Tier 1 full-scraped games. Filters per-language counts
    below `min_reviews` so noisy small-n estimates don't pollute downstream
    analysis (§5.1).
    """
    long = _per_language_p(pack.review_aggregates, pack.reviews_tier1, min_reviews=min_reviews)
    if long.is_empty():
        return WideTable(df=pl.DataFrame(), min_reviews=min_reviews)

    wide = long.pivot(values="p", index="app_id", on="language", aggregate_function="first")

    # Make sure every requested language exists as a column even if no game has data.
    for lang in languages:
        if lang not in wide.columns:
            wide = wide.with_columns(pl.lit(None, dtype=pl.Float64).alias(lang))

    # Friendly aliases.
    rename_map = {lang: f"p_{lang}" for lang in languages if lang in wide.columns}
    wide = wide.rename(rename_map)

    if not pack.games.is_empty():
        games_subset = pack.games.select(
            "app_id",
            "name",
            "release_date_iso",
            "genres",
            "developer",
            "publisher",
            "developer_country",
            "has_schinese",
            "has_tchinese",
            "has_english",
            "has_korean",
            "has_japanese",
            "price_us_cents",
            "price_cn_fen",
            "price_hk_cents",
            "metacritic_score",
            "opencritic_top_score",
            "opencritic_percent_recommended",
        )
        wide = wide.join(games_subset, on="app_id", how="left")
        # SQLite stores DATE as text; polars reads it back as Utf8. Coerce.
        if wide.schema.get("release_date_iso") == pl.Utf8:
            wide = wide.with_columns(pl.col("release_date_iso").str.to_date(strict=False))
        wide = wide.with_columns(
            release_year=pl.col("release_date_iso").dt.year(),
            genre_primary=pl.col("genres")
            .str.split(",")
            .list.first()
            .str.strip_chars()
            .fill_null("Unknown"),
        )

    derive = []
    if "p_english" in wide.columns and "p_schinese" in wide.columns:
        derive.append((pl.col("p_english") - pl.col("p_schinese")).alias("gap_en_zh"))
    if "p_english" in wide.columns and "p_tchinese" in wide.columns:
        derive.append((pl.col("p_english") - pl.col("p_tchinese")).alias("gap_en_tw"))
    if "p_schinese" in wide.columns and "p_tchinese" in wide.columns:
        derive.append((pl.col("p_schinese") - pl.col("p_tchinese")).alias("gap_zh_tw"))
    if derive:
        wide = wide.with_columns(derive)

    return WideTable(df=wide, min_reviews=min_reviews)


def merge_zh_share_at_release(wide: WideTable, share: pl.DataFrame) -> pl.DataFrame:
    """Join the Simplified Chinese hardware-survey share at each game's release month (§8.1)."""
    if wide.df.is_empty() or share.is_empty():
        return wide.df

    zh = (
        share.filter(pl.col("language").is_in(["Simplified Chinese", "schinese", "zh-Hans"]))
        .with_columns(month=pl.col("snapshot_date").dt.strftime("%Y-%m"))
        .group_by("month")
        .agg(pl.col("share_pct").mean().alias("zh_share"))
    )
    return wide.df.with_columns(release_month=pl.col("release_date_iso").dt.strftime("%Y-%m")).join(
        zh, left_on="release_month", right_on="month", how="left"
    )
