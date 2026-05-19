"""Loader for the Tier 1 manual-codes CSV (ANALYSIS_PLAN §10 / Phase 5).

Template lives at `templates/manual_codes_tier1.csv`; copy to
`data/manual_codes_tier1.csv` (gitignored) and fill in 0/1 columns for each
Tier 1 game before running Phase 5 analyses.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

REQUIRED_COLUMNS = (
    "app_id",
    "requires_ms_account",
    "requires_ea_account",
    "requires_epic_account",
    "requires_online",
    "has_anti_cheat",
    "china_cdn_ok",
)


def load_manual_codes(path: Path | str) -> pl.DataFrame:
    """Read the CSV and coerce boolean columns to 0/1 Int. Raises on missing columns."""
    df = pl.read_csv(Path(path))
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"manual_codes csv missing columns: {missing}")

    bool_cols = [c for c in REQUIRED_COLUMNS if c != "app_id"]
    return df.with_columns(
        [pl.col(c).cast(pl.Int8, strict=False).fill_null(0).alias(c) for c in bool_cols]
    )
