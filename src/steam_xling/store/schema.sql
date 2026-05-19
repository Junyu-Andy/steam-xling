-- Source of truth for the database schema (SPEC §6).
-- SQLAlchemy models in db.py must mirror this exactly.

CREATE TABLE IF NOT EXISTS universe (
    app_id INTEGER PRIMARY KEY,
    tier TEXT NOT NULL,                     -- 'tier1' | 'tier2'
    rationale_tag TEXT,                     -- only for tier1
    stratum_year INTEGER,                   -- only for tier2
    stratum_genre TEXT,
    stratum_has_zh BOOLEAN,
    discovered_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS games (
    app_id INTEGER PRIMARY KEY REFERENCES universe(app_id),
    name TEXT NOT NULL,
    type TEXT,
    release_date_iso DATE,
    developer TEXT,
    publisher TEXT,
    developer_country TEXT,                 -- from IGDB
    genres TEXT,                            -- csv
    categories TEXT,
    supported_languages_raw TEXT,
    has_schinese BOOLEAN,
    has_tchinese BOOLEAN,
    has_english BOOLEAN,
    has_japanese BOOLEAN,
    has_korean BOOLEAN,
    required_age INTEGER,
    controller_support TEXT,
    is_free BOOLEAN,
    price_us_cents INTEGER,
    price_cn_fen INTEGER,
    price_hk_cents INTEGER,
    recommendations_total INTEGER,
    metacritic_score INTEGER,
    opencritic_top_score INTEGER,
    opencritic_num_reviews INTEGER,
    opencritic_percent_recommended INTEGER,
    fetched_at TIMESTAMP NOT NULL
);

CREATE TABLE IF NOT EXISTS reviews (
    review_id INTEGER PRIMARY KEY,
    app_id INTEGER NOT NULL REFERENCES games(app_id),
    language TEXT NOT NULL,
    voted_up BOOLEAN NOT NULL,
    timestamp_created INTEGER NOT NULL,
    timestamp_updated INTEGER,
    votes_up INTEGER,
    votes_funny INTEGER,
    weighted_vote_score REAL,
    comment_count INTEGER,
    steam_purchase BOOLEAN,
    received_for_free BOOLEAN,
    written_during_early_access BOOLEAN,
    primarily_steam_deck BOOLEAN,
    author_steamid TEXT,
    author_num_games_owned INTEGER,
    author_num_reviews INTEGER,
    author_playtime_forever INTEGER,
    author_playtime_at_review INTEGER,
    author_playtime_last_two_weeks INTEGER,
    author_last_played INTEGER,
    review_text TEXT,                       -- nullable for tier2 light scrape
    developer_response TEXT,
    timestamp_dev_responded INTEGER,
    fetched_at TIMESTAMP NOT NULL,
    raw_payload_path TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_reviews_app_lang ON reviews(app_id, language);
CREATE INDEX IF NOT EXISTS idx_reviews_app_lang_ts
    ON reviews(app_id, language, timestamp_created);

CREATE TABLE IF NOT EXISTS review_aggregates (
    -- for tier2 light-scrape mode, the API-reported summary per language
    app_id INTEGER NOT NULL REFERENCES games(app_id),
    language TEXT NOT NULL,
    total_reviews INTEGER,
    total_positive INTEGER,
    total_negative INTEGER,
    review_score INTEGER,                   -- Steam's 0-9 scale
    review_score_desc TEXT,                 -- 'Very Positive' etc.
    fetched_at TIMESTAMP NOT NULL,
    PRIMARY KEY (app_id, language, fetched_at)
);

CREATE TABLE IF NOT EXISTS steam_language_share (
    snapshot_date DATE NOT NULL,
    language TEXT NOT NULL,
    share_pct REAL NOT NULL,
    wayback_url TEXT,
    PRIMARY KEY (snapshot_date, language)
);

-- Per-language scrape cursor checkpoint so a crashed scrape can resume
-- mid-game without re-fetching pages we already wrote to data/raw/.
CREATE TABLE IF NOT EXISTS scrape_checkpoints (
    app_id INTEGER NOT NULL,
    language TEXT NOT NULL,
    cursor TEXT NOT NULL,
    page_index INTEGER NOT NULL,
    finished BOOLEAN NOT NULL DEFAULT 0,
    updated_at TIMESTAMP NOT NULL,
    PRIMARY KEY (app_id, language)
);
