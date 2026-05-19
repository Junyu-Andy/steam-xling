from __future__ import annotations

from pathlib import Path

from sqlalchemy import select

from steam_xling.discover.tier1_cases import TIER1, populate_universe
from steam_xling.store.db import Universe, init_db, session_scope


def test_init_db_is_idempotent(isolated_env: Path) -> None:
    init_db()
    init_db()  # second call must not raise


def test_tier1_upsert_is_idempotent(isolated_env: Path) -> None:
    n1 = populate_universe()
    n2 = populate_universe()
    assert n1 == n2 == len(TIER1)
    with session_scope() as s:
        rows = list(s.execute(select(Universe.app_id)))
    assert len(rows) == len(TIER1)
