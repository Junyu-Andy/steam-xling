"""Tier 2: stratified sample of ~500 games (SPEC §3.2).

Algorithm:
  1. Pull SteamSpy `all` -> filter to owners >= 50,000.
  2. For each candidate, hit Steam `appdetails` for release_date + supported_languages.
  3. Filter to released 2015-2026 with at least one of {schinese, tchinese, english}.
  4. Stratify into cells (release_year x primary_genre x has_schinese).
  5. Take top N per cell by owner estimate (target ~5/cell).
  6. Write data/universe_tier2.csv and upsert into `universe` table.
"""

from __future__ import annotations

import csv
import logging
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from steam_xling.discover.steamspy import SteamSpyClient, parse_owner_estimate
from steam_xling.scrape.steam_appdetails import SteamAppDetailsClient
from steam_xling.store.db import Universe, init_db, session_scope

logger = logging.getLogger(__name__)

OWNER_FLOOR = 50_000
RELEASE_FROM = date(2015, 1, 1)
RELEASE_TO = date(2026, 4, 30)
TARGET_PER_CELL = 5


@dataclass(frozen=True)
class Tier2Candidate:
    app_id: int
    name: str
    owner_estimate: int
    stratum_year: int
    stratum_genre: str
    stratum_has_zh: bool


def _primary_genre(csv_str: str | None) -> str:
    if not csv_str:
        return "Unknown"
    return csv_str.split(",")[0].strip() or "Unknown"


def discover_tier2(
    *,
    csv_out: Path,
    owner_floor: int = OWNER_FLOOR,
    target_per_cell: int = TARGET_PER_CELL,
    max_candidates: int | None = None,
) -> int:
    """Run discovery end-to-end. Returns count written to universe table.

    Network-heavy; set `max_candidates` for testing/dev runs.
    """
    init_db()
    spy = SteamSpyClient()
    details = SteamAppDetailsClient()

    candidates: list[Tier2Candidate] = []
    seen = 0
    for record in spy.iter_all():
        seen += 1
        owner_estimate = parse_owner_estimate(record.get("owners"))
        if owner_estimate is None or owner_estimate < owner_floor:
            continue
        app_id = int(record["appid"])
        try:
            row = details.fetch_row(app_id)
        except Exception:
            logger.exception("appdetails failed for app_id=%s; skipping", app_id)
            continue
        if row is None or row.release_date_iso is None:
            continue
        if not (RELEASE_FROM <= row.release_date_iso <= RELEASE_TO):
            continue
        if not (row.has_schinese or row.has_tchinese or row.has_english):
            continue
        candidates.append(
            Tier2Candidate(
                app_id=app_id,
                name=row.name,
                owner_estimate=owner_estimate,
                stratum_year=row.release_date_iso.year,
                stratum_genre=_primary_genre(row.genres),
                stratum_has_zh=bool(row.has_schinese),
            )
        )
        if max_candidates is not None and len(candidates) >= max_candidates:
            break

    chosen = _stratify(candidates, target_per_cell)
    _write_csv(chosen, csv_out)
    _upsert_universe(chosen)
    logger.info("tier2: scanned=%d candidates=%d chosen=%d", seen, len(candidates), len(chosen))
    return len(chosen)


def _stratify(candidates: list[Tier2Candidate], target_per_cell: int) -> list[Tier2Candidate]:
    by_cell: dict[tuple[int, str, bool], list[Tier2Candidate]] = defaultdict(list)
    for c in candidates:
        by_cell[(c.stratum_year, c.stratum_genre, c.stratum_has_zh)].append(c)
    out: list[Tier2Candidate] = []
    for items in by_cell.values():
        items.sort(key=lambda c: c.owner_estimate, reverse=True)
        out.extend(items[:target_per_cell])
    return out


def _write_csv(rows: list[Tier2Candidate], out: Path) -> None:
    out.parent.mkdir(parents=True, exist_ok=True)
    with out.open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "app_id",
                "name",
                "stratum_year",
                "stratum_genre",
                "stratum_has_zh",
                "owner_estimate",
            ]
        )
        for r in rows:
            w.writerow(
                [
                    r.app_id,
                    r.name,
                    r.stratum_year,
                    r.stratum_genre,
                    int(r.stratum_has_zh),
                    r.owner_estimate,
                ]
            )


def _upsert_universe(rows: list[Tier2Candidate]) -> None:
    now = datetime.utcnow()
    with session_scope() as s:
        for r in rows:
            stmt = sqlite_insert(Universe).values(
                app_id=r.app_id,
                tier="tier2",
                rationale_tag=None,
                stratum_year=r.stratum_year,
                stratum_genre=r.stratum_genre,
                stratum_has_zh=r.stratum_has_zh,
                discovered_at=now,
            )
            # Don't downgrade tier1 -> tier2 if the same app_id is curated.
            stmt = stmt.on_conflict_do_nothing(index_elements=["app_id"])
            s.execute(stmt)
