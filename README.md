# steam-xling

Steam cross-language review analysis pipeline. Discovers a stratified universe of games,
scrapes per-language reviews from the public Steam `appreviews` API, enriches with
metadata from IGDB / OpenCritic / Steam Hardware Survey snapshots, and emits a
deterministic Parquet bundle ready for analysis in Jupyter or R.

See `SPEC.md` for the full design. This README only covers running the pipeline.

## Requirements

- Python >= 3.11
- ~5 GB free disk for raw JSON if running Tier 1 full scrape
- API tokens (see `.env.example`)

## Setup

```bash
git clone https://github.com/junyu-andy/steam-xling.git
cd steam-xling
python -m venv .venv && source .venv/bin/activate
make dev-install
cp .env.example .env   # then fill in the keys
```

### What you need to fill in `.env`

| Variable | Where to get it | When it matters |
|---|---|---|
| `STEAM_XLING_CONTACT_EMAIL` | your email | every HTTP call (User-Agent) |
| `TWITCH_CLIENT_ID` / `TWITCH_CLIENT_SECRET` | https://dev.twitch.tv/console — register an app, redirect URL `http://localhost` | Stage 3 IGDB enrichment |
| `OPENCRITIC_RAPIDAPI_KEY` | https://rapidapi.com/opencritic-opencritic-default/api/opencritic-api — subscribe to free tier | Stage 3 OpenCritic enrichment (Tier 1 only) |
| `STEAMID_HMAC_SALT` | `openssl rand -hex 32` once, never change | only when running `make analysis-pack` |

Stages 1 + 2 (Steam endpoints only) require no API keys.

## Pipeline

```bash
make discover-tier1            # curated case studies into the universe table
make discover-tier2            # stratified ~500 game sample from SteamSpy

make scrape-tier1              # full reviews, 7 languages, for Tier 1
make scrape-tier2-light        # per-language aggregates only (cheap)
# make scrape-tier2-full       # opt-in; ~5 GB raw JSON

make enrich                    # appdetails + IGDB + OpenCritic + hardware survey

make analysis-pack             # writes data/exports/pack_YYYYMMDD/
```

Each stage is idempotent and resumable. Raw API responses land in `data/raw/`
before parsing; the DB is rebuildable from `data/raw/` alone.

## Testing

```bash
make test         # unit tests
make smoke        # end-to-end against mocked fixtures, < 2 min
make lint
make typecheck
```

## Layout

```
src/steam_xling/
  config.py         all knobs (rate limits, language list, paths)
  discover/         Stage 1: universe building (Tier 1 hardcoded, Tier 2 SteamSpy)
  scrape/           Stage 2: appreviews + appdetails with cursor pagination + rate limit
  enrich/           Stage 3: IGDB, OpenCritic, Wayback Steam Hardware Survey
  store/            Stage 4: SQLite schema + SQLAlchemy models + Parquet export
  pack/             Stage 5: T+7/30/90/365d snapshot windows for analysis
  cli.py            Typer entrypoint
data/               gitignored
  raw/              raw JSON dumps, never deleted
  steam_xling.sqlite
  exports/          datestamped parquet bundles
```

## License

See `LICENSE`.
