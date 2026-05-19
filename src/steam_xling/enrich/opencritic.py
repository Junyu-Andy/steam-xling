"""OpenCritic enrichment for Tier 1 games (SPEC §5.3).

Uses the RapidAPI proxy of the OpenCritic API. Endpoints:

  GET /game/search?criteria={name}      -> list[{id, name, dist, ...}]
  GET /game/{id}                        -> details incl. topCriticScore, percentRecommended
  GET /review/game/{id}?skip=&sort=     -> per-review records (optional, not stored in v0.1)

The free RapidAPI tier has tight quota so we:
  * fuzzy-match by name, cache the chosen game_id per app_id in the raw dump,
  * never hit `/review/game/...` unless the PI opts in later,
  * dump every response to `data/raw/opencritic/` so we can rebuild without re-hitting.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from rapidfuzz import fuzz
from sqlalchemy import select, update
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from steam_xling.config import (
    HTTP_BACKOFF_INITIAL_SECONDS,
    HTTP_MAX_RETRIES,
    HTTP_TIMEOUT_SECONDS,
    Settings,
    get_settings,
)
from steam_xling.store.db import Game, Universe, init_db, session_scope

logger = logging.getLogger(__name__)

OPENCRITIC_BASE = "https://opencritic-api.p.rapidapi.com"
MIN_MATCH_SCORE = 90  # SPEC §5.2 "don't auto-match below 90% confidence"


@dataclass(frozen=True)
class OpenCriticMatch:
    """What we found and stored for a single Steam app_id."""

    app_id: int
    opencritic_id: int
    matched_name: str
    score: int


class OpenCriticClient:
    def __init__(
        self, settings: Settings | None = None, client: httpx.Client | None = None
    ) -> None:
        self.settings = settings or get_settings()
        if not self.settings.opencritic_rapidapi_key:
            raise RuntimeError("OPENCRITIC_RAPIDAPI_KEY not set. See .env.example.")
        self._client = client or httpx.Client(
            base_url=OPENCRITIC_BASE,
            timeout=HTTP_TIMEOUT_SECONDS,
            headers={
                "User-Agent": self.settings.user_agent,
                "X-RapidAPI-Key": self.settings.opencritic_rapidapi_key,
                "X-RapidAPI-Host": self.settings.opencritic_rapidapi_host,
            },
        )

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(HTTP_MAX_RETRIES),
        wait=wait_exponential(multiplier=HTTP_BACKOFF_INITIAL_SECONDS, max=600),
        reraise=True,
    )
    def _get(self, path: str, params: dict[str, Any] | None = None) -> httpx.Response:
        resp = self._client.get(path, params=params)
        if resp.status_code in (429, 500, 502, 503, 504):
            raise httpx.HTTPStatusError(
                f"opencritic returned {resp.status_code}",
                request=resp.request,
                response=resp,
            )
        resp.raise_for_status()
        return resp

    # --- raw endpoints --------------------------------------------------

    def search(self, name: str) -> list[dict[str, Any]]:
        resp = self._get("/game/search", params={"criteria": name})
        payload = resp.json()
        # API returns a bare list.
        return payload if isinstance(payload, list) else []

    def game(self, opencritic_id: int) -> dict[str, Any]:
        resp = self._get(f"/game/{opencritic_id}")
        payload = resp.json()
        return payload if isinstance(payload, dict) else {}

    # --- raw dump --------------------------------------------------------

    def _dump_raw(self, kind: str, app_id: int, payload: Any) -> Path:
        d = self.settings.raw_dir / "opencritic" / str(app_id)
        d.mkdir(parents=True, exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        p = d / f"{kind}_{ts}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return p


# --- matching + enrichment -------------------------------------------------


def best_match(
    name: str, candidates: list[dict[str, Any]], *, min_score: int = MIN_MATCH_SCORE
) -> tuple[dict[str, Any], int] | None:
    """Pick the OpenCritic search hit closest to `name`. Returns (record, score) or None.

    Uses RapidFuzz token_set_ratio to handle subtitles/edition suffixes
    ("Elden Ring: Shadow of the Erdtree" vs "Shadow of the Erdtree").
    """
    if not candidates:
        return None
    scored = [(c, int(fuzz.token_set_ratio(name, c.get("name", "")))) for c in candidates]
    scored.sort(key=lambda t: t[1], reverse=True)
    best, score = scored[0]
    if score < min_score:
        return None
    return best, score


def _flatten_game(payload: dict[str, Any]) -> dict[str, Any]:
    """Map the OpenCritic game payload to the columns on `games`."""

    def _maybe_int(v: Any) -> int | None:
        if v is None:
            return None
        try:
            return round(float(v))
        except (TypeError, ValueError):
            return None

    return {
        "opencritic_top_score": _maybe_int(payload.get("topCriticScore")),
        "opencritic_num_reviews": _maybe_int(payload.get("numReviews")),
        "opencritic_percent_recommended": _maybe_int(payload.get("percentRecommended")),
    }


def enrich_tier1(
    *,
    client: OpenCriticClient | None = None,
) -> list[OpenCriticMatch]:
    """For every Tier 1 game with a name in `games`, look up and store OpenCritic metrics.

    Skips rows that already have `opencritic_top_score` populated (idempotent).
    Returns the matches it made this run. Unmatched rows are logged for PI review.
    """
    init_db()
    cli = client or OpenCriticClient()

    matches: list[OpenCriticMatch] = []
    unmatched: list[tuple[int, str]] = []

    with session_scope() as s:
        stmt = (
            select(Game.app_id, Game.name, Game.opencritic_top_score)
            .join(Universe, Universe.app_id == Game.app_id)
            .where(Universe.tier == "tier1")
        )
        rows = list(s.execute(stmt))

    for app_id, name, existing in rows:
        if existing is not None:
            continue
        if not name:
            unmatched.append((app_id, ""))
            continue
        try:
            hits = cli.search(name)
            cli._dump_raw("search", app_id, hits)
            picked = best_match(name, hits)
            if picked is None:
                unmatched.append((app_id, name))
                continue
            record, score = picked
            oc_id = int(record["id"])
            detail = cli.game(oc_id)
            cli._dump_raw(f"game_{oc_id}", app_id, detail)
        except Exception:
            logger.exception("opencritic lookup failed for app_id=%s name=%r", app_id, name)
            unmatched.append((app_id, name))
            continue

        cols = _flatten_game(detail)
        with session_scope() as s:
            s.execute(update(Game).where(Game.app_id == app_id).values(**cols))
        matches.append(
            OpenCriticMatch(
                app_id=app_id, opencritic_id=oc_id, matched_name=record.get("name", ""), score=score
            )
        )

    if unmatched:
        _write_unmatched_log(unmatched)
    return matches


def _write_unmatched_log(rows: list[tuple[int, str]]) -> None:
    settings = get_settings()
    out = settings.export_dir / "opencritic_unmatched.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    existing = out.exists()
    with out.open("a", encoding="utf-8") as f:
        if not existing:
            f.write("app_id,name\n")
        for app_id, name in rows:
            safe_name = name.replace('"', '""')
            f.write(f'{app_id},"{safe_name}"\n')
