from __future__ import annotations

from steam_xling.config import LANGUAGE_NORMALIZATION, SCRAPE_LANGUAGES
from steam_xling.scrape.steam_appdetails import parse_supported_languages


def test_steam_codes_use_quirky_spellings() -> None:
    # SPEC §4.1: must be `schinese` and `koreana`, NOT `chinese` / `korean`.
    assert "schinese" in SCRAPE_LANGUAGES
    assert "koreana" in SCRAPE_LANGUAGES
    assert "chinese" not in SCRAPE_LANGUAGES
    assert "korean" not in SCRAPE_LANGUAGES


def test_normalization_covers_every_scraped_language() -> None:
    for code in SCRAPE_LANGUAGES:
        assert code in LANGUAGE_NORMALIZATION, code


def test_parse_supported_languages_handles_html_strong_tags() -> None:
    raw = "English<strong>*</strong>, Simplified Chinese, Japanese, Korean<br>"
    flags = parse_supported_languages(raw)
    assert flags["has_english"]
    assert flags["has_schinese"]
    assert flags["has_japanese"]
    assert flags["has_korean"]
    assert not flags["has_tchinese"]


def test_parse_supported_languages_none() -> None:
    flags = parse_supported_languages(None)
    assert not any(flags.values())
