"""Convenience script: refresh both tiers in one shot.

Run from the repo root:
    python scripts/refresh_universe.py [--max-tier2 N]
"""

from __future__ import annotations

import argparse

from steam_xling.config import get_settings
from steam_xling.discover.tier1_cases import populate_universe
from steam_xling.discover.tier2_stratified import discover_tier2


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--max-tier2",
        type=int,
        default=None,
        help="Cap on Tier 2 candidates considered (for dev runs).",
    )
    args = parser.parse_args()

    settings = get_settings()
    n1 = populate_universe()
    print(f"tier1: upserted {n1} rows")

    csv_out = settings.db_path.parent / "universe_tier2.csv"
    n2 = discover_tier2(csv_out=csv_out, max_candidates=args.max_tier2)
    print(f"tier2: chose {n2} games -> {csv_out}")


if __name__ == "__main__":
    main()
