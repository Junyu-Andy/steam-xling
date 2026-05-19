"""SQLAlchemy declarative models. Must mirror schema.sql exactly (SPEC §6)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date, datetime
from pathlib import Path

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    create_engine,
    text,
)
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from steam_xling.config import get_settings


class Base(DeclarativeBase):
    pass


class Universe(Base):
    __tablename__ = "universe"

    app_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    tier: Mapped[str] = mapped_column(String, nullable=False)
    rationale_tag: Mapped[str | None] = mapped_column(String)
    stratum_year: Mapped[int | None] = mapped_column(Integer)
    stratum_genre: Mapped[str | None] = mapped_column(String)
    stratum_has_zh: Mapped[bool | None] = mapped_column(Boolean)
    discovered_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Game(Base):
    __tablename__ = "games"

    app_id: Mapped[int] = mapped_column(Integer, ForeignKey("universe.app_id"), primary_key=True)
    name: Mapped[str] = mapped_column(String, nullable=False)
    type: Mapped[str | None] = mapped_column(String)
    release_date_iso: Mapped[date | None] = mapped_column(Date)
    developer: Mapped[str | None] = mapped_column(String)
    publisher: Mapped[str | None] = mapped_column(String)
    developer_country: Mapped[str | None] = mapped_column(String)
    genres: Mapped[str | None] = mapped_column(String)
    categories: Mapped[str | None] = mapped_column(String)
    supported_languages_raw: Mapped[str | None] = mapped_column(String)
    has_schinese: Mapped[bool | None] = mapped_column(Boolean)
    has_tchinese: Mapped[bool | None] = mapped_column(Boolean)
    has_english: Mapped[bool | None] = mapped_column(Boolean)
    has_japanese: Mapped[bool | None] = mapped_column(Boolean)
    has_korean: Mapped[bool | None] = mapped_column(Boolean)
    required_age: Mapped[int | None] = mapped_column(Integer)
    controller_support: Mapped[str | None] = mapped_column(String)
    is_free: Mapped[bool | None] = mapped_column(Boolean)
    price_us_cents: Mapped[int | None] = mapped_column(Integer)
    price_cn_fen: Mapped[int | None] = mapped_column(Integer)
    price_hk_cents: Mapped[int | None] = mapped_column(Integer)
    recommendations_total: Mapped[int | None] = mapped_column(Integer)
    metacritic_score: Mapped[int | None] = mapped_column(Integer)
    opencritic_top_score: Mapped[int | None] = mapped_column(Integer)
    opencritic_num_reviews: Mapped[int | None] = mapped_column(Integer)
    opencritic_percent_recommended: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class Review(Base):
    __tablename__ = "reviews"

    review_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_id: Mapped[int] = mapped_column(Integer, ForeignKey("games.app_id"), nullable=False)
    language: Mapped[str] = mapped_column(String, nullable=False)
    voted_up: Mapped[bool] = mapped_column(Boolean, nullable=False)
    timestamp_created: Mapped[int] = mapped_column(Integer, nullable=False)
    timestamp_updated: Mapped[int | None] = mapped_column(Integer)
    votes_up: Mapped[int | None] = mapped_column(Integer)
    votes_funny: Mapped[int | None] = mapped_column(Integer)
    weighted_vote_score: Mapped[float | None] = mapped_column(Float)
    comment_count: Mapped[int | None] = mapped_column(Integer)
    steam_purchase: Mapped[bool | None] = mapped_column(Boolean)
    received_for_free: Mapped[bool | None] = mapped_column(Boolean)
    written_during_early_access: Mapped[bool | None] = mapped_column(Boolean)
    primarily_steam_deck: Mapped[bool | None] = mapped_column(Boolean)
    author_steamid: Mapped[str | None] = mapped_column(String)
    author_num_games_owned: Mapped[int | None] = mapped_column(Integer)
    author_num_reviews: Mapped[int | None] = mapped_column(Integer)
    author_playtime_forever: Mapped[int | None] = mapped_column(Integer)
    author_playtime_at_review: Mapped[int | None] = mapped_column(Integer)
    author_playtime_last_two_weeks: Mapped[int | None] = mapped_column(Integer)
    author_last_played: Mapped[int | None] = mapped_column(Integer)
    review_text: Mapped[str | None] = mapped_column(String)
    developer_response: Mapped[str | None] = mapped_column(String)
    timestamp_dev_responded: Mapped[int | None] = mapped_column(Integer)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    raw_payload_path: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        Index("idx_reviews_app_lang", "app_id", "language"),
        Index("idx_reviews_app_lang_ts", "app_id", "language", "timestamp_created"),
    )


class ReviewAggregate(Base):
    __tablename__ = "review_aggregates"

    app_id: Mapped[int] = mapped_column(Integer, ForeignKey("games.app_id"), primary_key=True)
    language: Mapped[str] = mapped_column(String, primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime, primary_key=True)
    total_reviews: Mapped[int | None] = mapped_column(Integer)
    total_positive: Mapped[int | None] = mapped_column(Integer)
    total_negative: Mapped[int | None] = mapped_column(Integer)
    review_score: Mapped[int | None] = mapped_column(Integer)
    review_score_desc: Mapped[str | None] = mapped_column(String)


class SteamLanguageShare(Base):
    __tablename__ = "steam_language_share"

    snapshot_date: Mapped[date] = mapped_column(Date, primary_key=True)
    language: Mapped[str] = mapped_column(String, primary_key=True)
    share_pct: Mapped[float] = mapped_column(Float, nullable=False)
    wayback_url: Mapped[str | None] = mapped_column(String)


class ScrapeCheckpoint(Base):
    __tablename__ = "scrape_checkpoints"

    app_id: Mapped[int] = mapped_column(Integer, primary_key=True)
    language: Mapped[str] = mapped_column(String, primary_key=True)
    cursor: Mapped[str] = mapped_column(String, nullable=False)
    page_index: Mapped[int] = mapped_column(Integer, nullable=False)
    finished: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


def _make_engine(db_path: Path | str) -> Engine:
    db_path = Path(db_path)
    db_path.parent.mkdir(parents=True, exist_ok=True)
    return create_engine(f"sqlite:///{db_path}", future=True)


def init_db(db_path: Path | str | None = None) -> None:
    """Create all tables and indices. Idempotent; safe to call on every run."""
    settings = get_settings()
    path = db_path or settings.db_path
    engine = _make_engine(path)
    Base.metadata.create_all(engine)
    # SQLite pragmas: enable foreign keys, WAL for crash safety during scrape.
    with engine.begin() as conn:
        conn.execute(text("PRAGMA foreign_keys = ON"))
        conn.execute(text("PRAGMA journal_mode = WAL"))


@contextmanager
def session_scope(db_path: Path | str | None = None) -> Iterator[Session]:
    settings = get_settings()
    engine = _make_engine(db_path or settings.db_path)
    session = Session(engine, future=True)
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()
