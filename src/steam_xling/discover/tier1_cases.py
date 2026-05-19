"""Tier 1: hand-curated case-study games (SPEC §3.1).

PI will replace/extend this list. Each row is (app_id, name, rationale_tag).
The rationale tag is free-text but should slot into a small vocabulary so it
groups cleanly in analysis (e.g. 'review_bomb', 'localization_disparity', 'baseline').
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from steam_xling.store.db import Universe, init_db, session_scope


@dataclass(frozen=True)
class Tier1Entry:
    app_id: int
    name: str
    rationale_tag: str


# NOTE: placeholder starter set per SPEC §3.1. Replace before v0.1 ships.
TIER1: tuple[Tier1Entry, ...] = (
    Tier1Entry(2483190, "Forza Horizon 6", "ea_zh_mixed_vs_en_very_positive"),
    Tier1Entry(1030300, "Hollow Knight: Silksong", "high_anticipation_indie"),
    Tier1Entry(1865780, "Slay the Spire 2", "sequel_comparison"),
    Tier1Entry(1091500, "Cyberpunk 2077", "review_bomb_recovery"),
    Tier1Entry(1245620, "Elden Ring", "base_game"),
    Tier1Entry(2778580, "Elden Ring: Shadow of the Erdtree", "dlc_east_west_split"),
    Tier1Entry(2358720, "Black Myth: Wukong", "chinese_developer_reverse"),
    Tier1Entry(553850, "Helldivers 2", "psn_review_bomb"),
    Tier1Entry(1086940, "Baldur's Gate 3", "top_tier_localization"),
    Tier1Entry(730, "Counter-Strike 2", "long_tail_baseline"),
    Tier1Entry(570, "Dota 2", "long_tail_baseline"),
    Tier1Entry(578080, "PUBG", "2017_zh_influx_baseline"),
    Tier1Entry(1599340, "Lies of P", "korean_dev_surprise_hit"),
    Tier1Entry(1361210, "Carto", "small_indie_no_zh_control"),
)


def populate_universe() -> int:
    """Insert Tier 1 rows into the `universe` table. Idempotent.

    Returns the number of rows inserted or kept up-to-date.
    """
    init_db()
    now = datetime.utcnow()
    with session_scope() as s:
        for e in TIER1:
            stmt = sqlite_insert(Universe).values(
                app_id=e.app_id,
                tier="tier1",
                rationale_tag=e.rationale_tag,
                stratum_year=None,
                stratum_genre=None,
                stratum_has_zh=None,
                discovered_at=now,
            )
            # Don't overwrite an existing tier2 row's stratum metadata, but do
            # upgrade it to tier1 if the curated list claims it.
            stmt = stmt.on_conflict_do_update(
                index_elements=["app_id"],
                set_={"tier": "tier1", "rationale_tag": e.rationale_tag},
            )
            s.execute(stmt)
    return len(TIER1)
