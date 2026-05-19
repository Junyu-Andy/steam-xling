"""Typer CLI. Used by every Makefile target — keep it thin."""

from __future__ import annotations

import logging
from pathlib import Path

import typer
from sqlalchemy import select

from steam_xling.config import get_settings
from steam_xling.discover.tier1_cases import TIER1, populate_universe
from steam_xling.discover.tier2_stratified import discover_tier2
from steam_xling.enrich import igdb as igdb_enrich
from steam_xling.enrich import opencritic as opencritic_enrich
from steam_xling.enrich import steam_survey
from steam_xling.scrape.orchestrator import (
    enrich_appdetails_all,
    scrape_app,
    scrape_tier_aggregates,
)
from steam_xling.store.db import Universe, init_db, session_scope
from steam_xling.store.parquet_export import export_pack

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)

app = typer.Typer(no_args_is_help=True, add_completion=False)
discover_app = typer.Typer(help="Stage 1: build the universe of app_ids")
scrape_app_cli = typer.Typer(help="Stage 2: pull reviews")
enrich_app = typer.Typer(help="Stage 3: external metadata")
app.add_typer(discover_app, name="discover")
app.add_typer(scrape_app_cli, name="scrape")
app.add_typer(enrich_app, name="enrich")


# --- discover ----------------------------------------------------------------


@discover_app.command("tier1")
def discover_tier1_cmd() -> None:
    """Populate the universe table with the curated Tier 1 case-study list."""
    n = populate_universe()
    typer.echo(f"tier1: upserted {n} rows")


@discover_app.command("tier2")
def discover_tier2_cmd(
    max_candidates: int | None = typer.Option(
        None, help="Cap on candidates considered. Useful for dev runs."
    ),
) -> None:
    """Discover a stratified ~500-game Tier 2 sample from SteamSpy + appdetails."""
    out = get_settings().db_path.parent / "universe_tier2.csv"
    n = discover_tier2(csv_out=out, max_candidates=max_candidates)
    typer.echo(f"tier2: chose {n} games -> {out}")


# --- scrape ------------------------------------------------------------------


@scrape_app_cli.command("tier1")
def scrape_tier1_cmd() -> None:
    """Full review scrape across 7 languages for every Tier 1 game."""
    init_db()
    with session_scope() as s:
        ids = [r[0] for r in s.execute(select(Universe.app_id).where(Universe.tier == "tier1"))]
    if not ids:
        typer.echo("no tier1 games in universe — run `discover tier1` first")
        raise typer.Exit(code=1)
    total = 0
    for app_id in ids:
        n = scrape_app(app_id)
        typer.echo(f"app_id={app_id}: +{n} new reviews")
        total += n
    typer.echo(f"tier1 scrape complete: {total} new reviews across {len(ids)} games")


@scrape_app_cli.command("tier2")
def scrape_tier2_cmd(
    light: bool = typer.Option(False, "--light", help="Only fetch query_summary aggregates."),
    full: bool = typer.Option(False, "--full", help="Full review scrape — opt-in, expensive."),
) -> None:
    """Tier 2: pick one of --light (per-language aggregates) or --full (all reviews)."""
    if light == full:
        typer.echo("pick exactly one of --light or --full", err=True)
        raise typer.Exit(code=2)
    if light:
        n = scrape_tier_aggregates(tier="tier2")
        typer.echo(f"tier2 light: wrote {n} aggregate rows")
        return
    init_db()
    with session_scope() as s:
        ids = [r[0] for r in s.execute(select(Universe.app_id).where(Universe.tier == "tier2"))]
    total = 0
    for app_id in ids:
        total += scrape_app(app_id)
    typer.echo(f"tier2 full scrape complete: {total} new reviews across {len(ids)} games")


# --- enrich ------------------------------------------------------------------


@enrich_app.command("appdetails")
def enrich_appdetails_cmd() -> None:
    n = enrich_appdetails_all()
    typer.echo(f"appdetails: updated {n} games")


@enrich_app.command("igdb")
def enrich_igdb_cmd() -> None:
    n = igdb_enrich.enrich_all()
    typer.echo(f"igdb: filled developer_country for {n} games")


@enrich_app.command("opencritic")
def enrich_opencritic_cmd() -> None:
    matches = opencritic_enrich.enrich_tier1()
    typer.echo(f"opencritic: matched {len(matches)} tier1 games")


@enrich_app.command("survey")
def enrich_survey_cmd(
    from_year: int = typer.Option(2015, help="Start year for backfill (SPEC §5.4)."),
) -> None:
    n = steam_survey.backfill(from_year=from_year)
    typer.echo(f"steam survey: upserted {n} language-share rows")


# --- pack --------------------------------------------------------------------


_OUT_OPT = typer.Option(None, help="Override output dir.")


@app.command()
def pack(out: Path | None = _OUT_OPT) -> None:
    """Emit the analysis pack (data/exports/pack_YYYYMMDD/)."""
    path = export_pack(out)
    typer.echo(f"pack: wrote {path}")


# --- diag --------------------------------------------------------------------


@app.command("info")
def info() -> None:
    """Print resolved settings (no secrets) for debugging."""
    s = get_settings()
    typer.echo(f"contact_email     = {s.contact_email}")
    typer.echo(f"db_path           = {s.db_path}")
    typer.echo(f"raw_dir           = {s.raw_dir}")
    typer.echo(f"export_dir        = {s.export_dir}")
    typer.echo(f"languages         = {','.join(s.languages)}")
    typer.echo(f"twitch creds      = {'set' if s.twitch_client_id else 'unset'}")
    typer.echo(f"opencritic key    = {'set' if s.opencritic_rapidapi_key else 'unset'}")
    typer.echo(f"hmac salt         = {'set' if s.steamid_hmac_salt else 'unset'}")
    typer.echo(f"tier1 entries     = {len(TIER1)}")


if __name__ == "__main__":
    app()
