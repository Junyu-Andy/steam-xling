"""IGDB enrichment via Twitch OAuth (SPEC §5.2).

Key column we pull: `developer_country` (Chinese-developer reverse test).
Auxiliary: franchise, game_modes, themes, player_perspectives.

Matching is fuzzy by name + release_year. Unmatched games are logged to
`data/exports/igdb_unmatched.csv` for the PI to resolve manually.
"""

from __future__ import annotations

import json
import logging
import time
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
from steam_xling.store.db import Game, init_db, session_scope

logger = logging.getLogger(__name__)

TWITCH_TOKEN_URL = "https://id.twitch.tv/oauth2/token"
IGDB_BASE = "https://api.igdb.com/v4"
MIN_MATCH_SCORE = 90


@dataclass
class _Token:
    access_token: str
    expires_at: float


class IGDBClient:
    def __init__(
        self, settings: Settings | None = None, client: httpx.Client | None = None
    ) -> None:
        self.settings = settings or get_settings()
        if not (self.settings.twitch_client_id and self.settings.twitch_client_secret):
            raise RuntimeError("TWITCH_CLIENT_ID / TWITCH_CLIENT_SECRET not set. See .env.example.")
        self._client = client or httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS,
            headers={"User-Agent": self.settings.user_agent},
        )
        self._token: _Token | None = None

    def _ensure_token(self) -> str:
        now = time.time()
        if self._token and self._token.expires_at - 60 > now:
            return self._token.access_token
        resp = self._client.post(
            TWITCH_TOKEN_URL,
            params={
                "client_id": self.settings.twitch_client_id,
                "client_secret": self.settings.twitch_client_secret,
                "grant_type": "client_credentials",
            },
        )
        resp.raise_for_status()
        body = resp.json()
        self._token = _Token(
            access_token=body["access_token"],
            expires_at=now + int(body.get("expires_in", 3600)),
        )
        return self._token.access_token

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(HTTP_MAX_RETRIES),
        wait=wait_exponential(multiplier=HTTP_BACKOFF_INITIAL_SECONDS, max=600),
        reraise=True,
    )
    def _post(self, path: str, body: str) -> httpx.Response:
        assert self.settings.twitch_client_id is not None
        token = self._ensure_token()
        resp = self._client.post(
            f"{IGDB_BASE}{path}",
            content=body,
            headers={
                "Client-ID": self.settings.twitch_client_id,
                "Authorization": f"Bearer {token}",
            },
        )
        if resp.status_code in (429, 500, 502, 503, 504):
            raise httpx.HTTPStatusError(
                f"igdb returned {resp.status_code}", request=resp.request, response=resp
            )
        resp.raise_for_status()
        return resp

    def search_games(self, name: str) -> list[dict[str, Any]]:
        # IGDB's "apicalypse" query language; raw text body.
        body = (
            f'search "{name.replace(chr(34), "")}"; '
            "fields name, first_release_date, involved_companies.company.name, "
            "involved_companies.company.country, involved_companies.developer, "
            "franchise.name, game_modes.name, themes.name, player_perspectives.name; "
            "limit 10;"
        )
        resp = self._post("/games", body)
        payload = resp.json()
        self._dump_raw("search", name, payload)
        return payload if isinstance(payload, list) else []

    def _dump_raw(self, kind: str, key: str, payload: Any) -> Path:
        d = self.settings.raw_dir / "igdb"
        d.mkdir(parents=True, exist_ok=True)
        ts = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ")
        safe = "".join(c if c.isalnum() else "_" for c in key)[:60]
        p = d / f"{kind}_{safe}_{ts}.json"
        p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return p


def best_match(
    name: str, release_year: int | None, hits: list[dict[str, Any]]
) -> tuple[dict[str, Any], int] | None:
    """Score IGDB hits by name similarity, with a +5 bonus for matching release year."""
    if not hits:
        return None
    scored = []
    for h in hits:
        score = int(fuzz.token_set_ratio(name, h.get("name", "")))
        if release_year and h.get("first_release_date"):
            try:
                yr = datetime.utcfromtimestamp(int(h["first_release_date"])).year
            except (TypeError, ValueError, OSError):
                yr = None
            if yr == release_year:
                score = min(100, score + 5)
        scored.append((h, score))
    scored.sort(key=lambda t: t[1], reverse=True)
    pick, score = scored[0]
    if score < MIN_MATCH_SCORE:
        return None
    return pick, score


def _extract_developer_country(record: dict[str, Any]) -> str | None:
    """Pick the first developer-marked involved_company that has a country."""
    for ic in record.get("involved_companies") or []:
        if not ic.get("developer"):
            continue
        company = ic.get("company") or {}
        country = company.get("country")
        if country:
            return str(country)
    return None


def enrich_all() -> int:
    """Match every game in `games` against IGDB and fill `developer_country`.

    Returns the number of rows updated.
    """
    init_db()
    cli = IGDBClient()

    with session_scope() as s:
        rows = list(
            s.execute(select(Game.app_id, Game.name, Game.release_date_iso, Game.developer_country))
        )

    unmatched: list[tuple[int, str]] = []
    updated = 0
    for app_id, name, release_date_iso, existing in rows:
        if existing:
            continue
        if not name:
            continue
        try:
            hits = cli.search_games(name)
        except Exception:
            logger.exception("igdb search failed for app_id=%s", app_id)
            unmatched.append((app_id, name))
            continue
        year = release_date_iso.year if release_date_iso else None
        picked = best_match(name, year, hits)
        if picked is None:
            unmatched.append((app_id, name))
            continue
        record, _score = picked
        country = _extract_developer_country(record)
        if not country:
            unmatched.append((app_id, name))
            continue
        with session_scope() as s:
            s.execute(update(Game).where(Game.app_id == app_id).values(developer_country=country))
        updated += 1

    if unmatched:
        _write_unmatched(unmatched)
    return updated


def _write_unmatched(rows: list[tuple[int, str]]) -> None:
    settings = get_settings()
    out = settings.export_dir / "igdb_unmatched.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    existing = out.exists()
    with out.open("a", encoding="utf-8") as f:
        if not existing:
            f.write("app_id,name\n")
        for app_id, name in rows:
            safe = name.replace('"', '""')
            f.write(f'{app_id},"{safe}"\n')
