"""Steam Hardware & Software Survey historical scraper via the Wayback CDX API (SPEC §5.4).

Algorithm:
  1. For each month from 2015-01 to current, query the CDX API for snapshots.
  2. Take the first snapshot in that month.
  3. Fetch the Wayback-cached HTML, parse the 'Language' table.
  4. Upsert into `steam_language_share`.
"""

from __future__ import annotations

import logging
import time
from calendar import monthrange
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from tenacity import retry, retry_if_exception_type, stop_after_attempt, wait_exponential

from steam_xling.config import (
    HTTP_BACKOFF_INITIAL_SECONDS,
    HTTP_MAX_RETRIES,
    HTTP_TIMEOUT_SECONDS,
    Settings,
    get_settings,
)
from steam_xling.store.db import SteamLanguageShare, init_db, session_scope

logger = logging.getLogger(__name__)

CDX_URL = "https://web.archive.org/cdx/search/cdx"
SURVEY_PATH = "store.steampowered.com/hwsurvey/Steam-Hardware-Software-Survey-Welcome-to-Steam"


@dataclass(frozen=True)
class SurveySnapshot:
    snapshot_date: date
    wayback_url: str
    rows: dict[str, float]  # language -> share_pct


def _months(from_date: date, to_date: date) -> Iterator[tuple[int, int]]:
    y, m = from_date.year, from_date.month
    while (y, m) <= (to_date.year, to_date.month):
        yield y, m
        m += 1
        if m == 13:
            m = 1
            y += 1


class WaybackSurveyClient:
    def __init__(
        self, settings: Settings | None = None, client: httpx.Client | None = None
    ) -> None:
        self.settings = settings or get_settings()
        self._client = client or httpx.Client(
            timeout=HTTP_TIMEOUT_SECONDS,
            headers={"User-Agent": self.settings.user_agent},
        )

    @retry(
        retry=retry_if_exception_type(httpx.HTTPError),
        stop=stop_after_attempt(HTTP_MAX_RETRIES),
        wait=wait_exponential(multiplier=HTTP_BACKOFF_INITIAL_SECONDS, max=600),
        reraise=True,
    )
    def _get(self, url: str, params: dict[str, Any] | None = None) -> httpx.Response:
        resp = self._client.get(url, params=params)
        if resp.status_code in (429, 500, 502, 503, 504):
            raise httpx.HTTPStatusError(
                f"wayback returned {resp.status_code}",
                request=resp.request,
                response=resp,
            )
        resp.raise_for_status()
        return resp

    def find_snapshot(self, year: int, month: int) -> tuple[date, str] | None:
        """Return (snapshot_date, archive_url) for the first capture in this month."""
        last_day = monthrange(year, month)[1]
        params = {
            "url": SURVEY_PATH,
            "from": f"{year:04d}{month:02d}01",
            "to": f"{year:04d}{month:02d}{last_day:02d}",
            "output": "json",
            "limit": 1,
            "filter": "statuscode:200",
        }
        resp = self._get(CDX_URL, params=params)
        rows = resp.json()
        if not rows or len(rows) < 2:
            return None
        header, first = rows[0], rows[1]
        idx = {name: i for i, name in enumerate(header)}
        ts = first[idx["timestamp"]]
        original = first[idx["original"]]
        snap_date = datetime.strptime(ts[:8], "%Y%m%d").date()
        archive_url = f"https://web.archive.org/web/{ts}/{original}"
        return snap_date, archive_url

    def fetch_html(self, archive_url: str) -> str:
        resp = self._get(archive_url)
        return resp.text

    def _dump_raw(self, snap_date: date, html: str) -> Path:
        d = self.settings.raw_dir / "hwsurvey"
        d.mkdir(parents=True, exist_ok=True)
        p = d / f"{snap_date.isoformat()}.html"
        p.write_text(html, encoding="utf-8")
        return p


def parse_language_table(html: str) -> dict[str, float]:
    """Find the table whose section header is 'Language' and return {lang: pct}.

    The survey markup has shifted over the years; we try a few locator strategies.
    """
    soup = BeautifulSoup(html, "lxml")
    result: dict[str, float] = {}

    # Strategy 1: locate a header element whose text contains 'Language', then take the
    # next table with rows of (label, pct, delta).
    for header in soup.find_all(["h1", "h2", "h3", "div"], string=True):
        text = (header.get_text() or "").strip().lower()
        if text == "language" or text.startswith("language "):
            table = header.find_next("table")
            if table is None:
                continue
            for tr in table.find_all("tr"):
                cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
                if len(cells) < 2:
                    continue
                label = cells[0]
                pct = _coerce_pct(cells[1])
                if pct is not None and label:
                    result[label] = pct
            if result:
                return result

    # Strategy 2: any table that has a row labeled 'English' with a pct in col 2.
    for table in soup.find_all("table"):
        rows = table.find_all("tr")
        candidate: dict[str, float] = {}
        for tr in rows:
            cells = [td.get_text(strip=True) for td in tr.find_all(["td", "th"])]
            if len(cells) < 2:
                continue
            label = cells[0]
            pct = _coerce_pct(cells[1])
            if pct is not None and label:
                candidate[label] = pct
        if "English" in candidate and "Simplified Chinese" in candidate:
            return candidate

    return result


def _coerce_pct(s: str) -> float | None:
    s = s.strip().replace("%", "")
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def backfill(from_year: int = 2015, to_date: date | None = None) -> int:
    """Walk months, fetch snapshots, persist. Returns rows inserted/updated."""
    init_db()
    cli = WaybackSurveyClient()
    target_end = to_date or date.today()
    inserted = 0
    for y, m in _months(date(from_year, 1, 1), target_end):
        try:
            found = cli.find_snapshot(y, m)
        except Exception:
            logger.exception("CDX lookup failed for %04d-%02d", y, m)
            continue
        if found is None:
            logger.info("no snapshot for %04d-%02d", y, m)
            continue
        snap_date, url = found
        try:
            html = cli.fetch_html(url)
        except Exception:
            logger.exception("wayback fetch failed for %s", url)
            continue
        cli._dump_raw(snap_date, html)
        rows = parse_language_table(html)
        if not rows:
            logger.warning("no language rows parsed at %s", url)
            continue
        with session_scope() as s:
            for lang, pct in rows.items():
                stmt = sqlite_insert(SteamLanguageShare).values(
                    snapshot_date=snap_date,
                    language=lang,
                    share_pct=pct,
                    wayback_url=url,
                )
                stmt = stmt.on_conflict_do_update(
                    index_elements=["snapshot_date", "language"],
                    set_={"share_pct": pct, "wayback_url": url},
                )
                s.execute(stmt)
                inserted += 1
        # Be polite — Wayback throttles.
        time.sleep(1.0)
    return inserted
