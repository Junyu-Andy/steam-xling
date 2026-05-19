"""Export DB tables to Parquet for the analysis pack (SPEC §7)."""

from __future__ import annotations

import hashlib
import hmac
import json
from datetime import datetime
from pathlib import Path

import polars as pl
from sqlalchemy import create_engine

from steam_xling.config import get_settings


def _engine_uri(db_path: Path) -> str:
    return f"sqlite:///{db_path}"


def _hash_steamid(steamid: str | None, salt: bytes) -> str | None:
    if steamid is None:
        return None
    return hmac.new(salt, steamid.encode("utf-8"), hashlib.sha256).hexdigest()


def export_pack(pack_dir: Path | None = None) -> Path:
    """Write a dated parquet bundle to data/exports/pack_YYYYMMDD/.

    Returns the bundle directory.
    """
    settings = get_settings()
    if settings.steamid_hmac_salt is None:
        raise RuntimeError(
            "STEAMID_HMAC_SALT not set. Generate one with `openssl rand -hex 32` "
            "and write to .env before running analysis-pack (SPEC §9)."
        )
    salt = settings.steamid_hmac_salt.encode("utf-8")

    today = datetime.utcnow().strftime("%Y%m%d")
    out = pack_dir or settings.export_dir / f"pack_{today}"
    out.mkdir(parents=True, exist_ok=True)

    uri = _engine_uri(settings.db_path)
    engine = create_engine(uri, future=True)

    games = pl.read_database(query="SELECT * FROM games", connection=engine)
    games.write_parquet(out / "games.parquet")

    aggregates = pl.read_database(query="SELECT * FROM review_aggregates", connection=engine)
    aggregates.write_parquet(out / "review_aggregates.parquet")

    survey = pl.read_database(query="SELECT * FROM steam_language_share", connection=engine)
    survey.write_parquet(out / "steam_language_share.parquet")

    # Tier 1 reviews only (full text); steamids hashed for privacy.
    reviews_tier1 = pl.read_database(
        query="""
            SELECT r.*
            FROM reviews r
            JOIN universe u ON u.app_id = r.app_id
            WHERE u.tier = 'tier1'
        """,
        connection=engine,
    )
    if reviews_tier1.height > 0:
        reviews_tier1 = reviews_tier1.with_columns(
            pl.col("author_steamid")
            .map_elements(lambda s: _hash_steamid(s, salt), return_dtype=pl.Utf8)
            .alias("author_steamid")
        )
    reviews_tier1.write_parquet(out / "reviews_tier1.parquet")

    # Snapshots — see pack.snapshots
    from steam_xling.pack.snapshots import compute_snapshots

    snapshots = compute_snapshots(engine)
    snapshots.write_parquet(out / "snapshots.parquet")

    manifest = {
        "built_at_utc": datetime.utcnow().isoformat() + "Z",
        "row_counts": {
            "games": int(games.height),
            "review_aggregates": int(aggregates.height),
            "reviews_tier1": int(reviews_tier1.height),
            "steam_language_share": int(survey.height),
            "snapshots": int(snapshots.height),
        },
        "db_path": str(settings.db_path),
    }
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2))
    return out
