.PHONY: help install dev-install analysis-install lint typecheck test smoke \
        discover-tier1 discover-tier2 \
        scrape-tier1 scrape-tier2-light scrape-tier2-full \
        enrich enrich-appdetails enrich-igdb enrich-opencritic enrich-survey \
        analysis-pack pack-mock notebook clean-data

PY := python

help:
	@echo "Targets:"
	@echo "  install            pip install -e ."
	@echo "  dev-install        pip install -e .[dev] + pre-commit hooks"
	@echo "  lint               ruff check"
	@echo "  typecheck          mypy --strict"
	@echo "  test               pytest"
	@echo "  smoke              end-to-end smoke pipeline against mocked fixtures"
	@echo ""
	@echo "  discover-tier1     populate universe with curated Tier 1 list"
	@echo "  discover-tier2     stratified sample of ~500 games from SteamSpy"
	@echo ""
	@echo "  scrape-tier1       full review scrape (7 languages) for Tier 1"
	@echo "  scrape-tier2-light per-language aggregate counts only (query_summary)"
	@echo "  scrape-tier2-full  opt-in full scrape for Tier 2"
	@echo ""
	@echo "  enrich             appdetails + IGDB + OpenCritic + hardware survey"
	@echo "  analysis-pack      emit data/exports/pack_YYYYMMDD/"

install:
	$(PY) -m pip install -e .

dev-install:
	$(PY) -m pip install -e .[dev]
	pre-commit install

lint:
	ruff check src tests
	ruff format --check src tests

typecheck:
	mypy --strict src

test:
	pytest

smoke:
	pytest -m smoke

discover-tier1:
	$(PY) -m steam_xling.cli discover tier1

discover-tier2:
	$(PY) -m steam_xling.cli discover tier2

scrape-tier1:
	$(PY) -m steam_xling.cli scrape tier1

scrape-tier2-light:
	$(PY) -m steam_xling.cli scrape tier2 --light

scrape-tier2-full:
	$(PY) -m steam_xling.cli scrape tier2 --full

enrich: enrich-appdetails enrich-igdb enrich-opencritic enrich-survey

enrich-appdetails:
	$(PY) -m steam_xling.cli enrich appdetails

enrich-igdb:
	$(PY) -m steam_xling.cli enrich igdb

enrich-opencritic:
	$(PY) -m steam_xling.cli enrich opencritic

enrich-survey:
	$(PY) -m steam_xling.cli enrich survey

analysis-pack:
	$(PY) -m steam_xling.cli pack

pack-mock:
	$(PY) scripts/build_mock_pack.py

analysis-install:
	$(PY) -m pip install -e .[analysis]

notebook:
	jupyter lab notebooks/

clean-data:
	@echo "Refusing. Remove data/ manually if you really mean it."
