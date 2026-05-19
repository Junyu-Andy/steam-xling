"""High-level scrape workflows. Used by the CLI; thin wrappers around clients."""

from __future__ import annotations

import logging
from datetime import datetime

from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from steam_xling.config import SCRAPE_LANGUAGES
from steam_xling.scrape.steam_appdetails import SteamAppDetailsClient
from steam_xling.scrape.steam_reviews import (
    SteamReviewsClient,
    review_to_db_row,
)
from steam_xling.store.db import (
    Game,
    Review,
    ReviewAggregate,
    ScrapeCheckpoint,
    Universe,
    init_db,
    session_scope,
)

logger = logging.getLogger(__name__)


def _checkpoint_for(app_id: int, language: str) -> tuple[str, int, bool]:
    with session_scope() as s:
        row = s.get(ScrapeCheckpoint, (app_id, language))
        if row is None:
            return "*", 0, False
        return row.cursor, row.page_index, row.finished


def _save_checkpoint(app_id: int, language: str, cursor: str, page: int, finished: bool) -> None:
    with session_scope() as s:
        stmt = sqlite_insert(ScrapeCheckpoint).values(
            app_id=app_id,
            language=language,
            cursor=cursor,
            page_index=page,
            finished=finished,
            updated_at=datetime.utcnow(),
        )
        stmt = stmt.on_conflict_do_update(
            index_elements=["app_id", "language"],
            set_={
                "cursor": cursor,
                "page_index": page,
                "finished": finished,
                "updated_at": datetime.utcnow(),
            },
        )
        s.execute(stmt)


def scrape_app(
    app_id: int,
    *,
    languages: tuple[str, ...] = SCRAPE_LANGUAGES,
    client: SteamReviewsClient | None = None,
) -> int:
    """Scrape ALL reviews for one game across the given languages. Idempotent / resumable.

    Returns the number of new review rows inserted.
    """
    init_db()
    cli = client or SteamReviewsClient()
    inserted = 0

    for language in languages:
        cursor, page_index, finished = _checkpoint_for(app_id, language)
        if finished:
            logger.info("skip app=%s lang=%s (already finished)", app_id, language)
            continue

        for page in cli.iter_pages(
            app_id,
            language,
            start_cursor=cursor,
            page_index_start=page_index,
        ):
            with session_scope() as s:
                for raw in page.parsed.reviews:
                    row = review_to_db_row(
                        raw,
                        app_id=app_id,
                        raw_payload_path=page.raw_path,
                        fetched_at=datetime.utcnow(),
                    )
                    # Upsert: skip duplicates by review_id (PRIMARY KEY).
                    stmt = sqlite_insert(Review).values(**row)
                    stmt = stmt.on_conflict_do_nothing(index_elements=["review_id"])
                    result = s.execute(stmt)
                    # CursorResult exposes rowcount at runtime; the typed Result
                    # base class doesn't, hence the getattr.
                    rc = getattr(result, "rowcount", 0) or 0
                    if rc > 0:
                        inserted += 1

            next_cursor = page.next_cursor or page.cursor_used
            _save_checkpoint(app_id, language, next_cursor, page.page_index, finished=False)

        _save_checkpoint(app_id, language, cursor or "*", page_index, finished=True)

    return inserted


def scrape_tier_aggregates(
    *,
    tier: str = "tier2",
    languages: tuple[str, ...] = SCRAPE_LANGUAGES,
    client: SteamReviewsClient | None = None,
) -> int:
    """Light scrape: per-language `query_summary` only, no individual reviews."""
    init_db()
    cli = client or SteamReviewsClient()

    with session_scope() as s:
        rows = list(s.execute(select(Universe.app_id).where(Universe.tier == tier)))
    app_ids = [r[0] for r in rows]

    inserted = 0
    for app_id in app_ids:
        for lang in languages:
            try:
                summary = cli.fetch_summary(app_id, lang)
            except Exception:
                logger.exception("summary failed app=%s lang=%s", app_id, lang)
                continue
            with session_scope() as s:
                stmt = sqlite_insert(ReviewAggregate).values(
                    app_id=app_id,
                    language=lang,
                    total_reviews=summary.total_reviews,
                    total_positive=summary.total_positive,
                    total_negative=summary.total_negative,
                    review_score=summary.review_score,
                    review_score_desc=summary.review_score_desc,
                    fetched_at=datetime.utcnow(),
                )
                s.execute(stmt)
                inserted += 1
    return inserted


def enrich_appdetails_all() -> int:
    """Populate the `games` table from `appdetails` for every row in `universe`."""
    init_db()
    cli = SteamAppDetailsClient()

    with session_scope() as s:
        ids = [r[0] for r in s.execute(select(Universe.app_id))]

    updated = 0
    for app_id in ids:
        row = cli.fetch_row(app_id)
        if row is None:
            continue
        with session_scope() as s:
            stmt = sqlite_insert(Game).values(
                app_id=row.app_id,
                name=row.name,
                type=row.type,
                release_date_iso=row.release_date_iso,
                developer=row.developer,
                publisher=row.publisher,
                genres=row.genres,
                categories=row.categories,
                supported_languages_raw=row.supported_languages_raw,
                has_schinese=row.has_schinese,
                has_tchinese=row.has_tchinese,
                has_english=row.has_english,
                has_japanese=row.has_japanese,
                has_korean=row.has_korean,
                required_age=row.required_age,
                controller_support=row.controller_support,
                is_free=row.is_free,
                price_us_cents=row.price_us_cents,
                price_cn_fen=row.price_cn_fen,
                price_hk_cents=row.price_hk_cents,
                recommendations_total=row.recommendations_total,
                metacritic_score=row.metacritic_score,
                fetched_at=row.fetched_at,
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["app_id"],
                set_={
                    "name": row.name,
                    "type": row.type,
                    "release_date_iso": row.release_date_iso,
                    "developer": row.developer,
                    "publisher": row.publisher,
                    "genres": row.genres,
                    "categories": row.categories,
                    "supported_languages_raw": row.supported_languages_raw,
                    "has_schinese": row.has_schinese,
                    "has_tchinese": row.has_tchinese,
                    "has_english": row.has_english,
                    "has_japanese": row.has_japanese,
                    "has_korean": row.has_korean,
                    "required_age": row.required_age,
                    "controller_support": row.controller_support,
                    "is_free": row.is_free,
                    "price_us_cents": row.price_us_cents,
                    "price_cn_fen": row.price_cn_fen,
                    "price_hk_cents": row.price_hk_cents,
                    "recommendations_total": row.recommendations_total,
                    "metacritic_score": row.metacritic_score,
                    "fetched_at": row.fetched_at,
                },
            )
            s.execute(stmt)
            updated += 1
    return updated
