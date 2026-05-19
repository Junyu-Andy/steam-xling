from __future__ import annotations

from datetime import date

from steam_xling.scrape.steam_appdetails import parse_appdetails


def _wrap(data: dict, app_id: int = 1245620, success: bool = True) -> dict:
    return {str(app_id): {"success": success, "data": data}}


def test_parse_appdetails_success_with_all_regions() -> None:
    us = _wrap(
        {
            "name": "Elden Ring",
            "type": "game",
            "release_date": {"date": "25 Feb, 2022"},
            "developers": ["FromSoftware"],
            "publishers": ["Bandai Namco"],
            "genres": [{"description": "Action"}, {"description": "RPG"}],
            "categories": [{"description": "Single-player"}],
            "supported_languages": "English<strong>*</strong>, Simplified Chinese, Japanese",
            "required_age": 17,
            "controller_support": "full",
            "is_free": False,
            "price_overview": {"initial": 5999, "currency": "USD"},
            "recommendations": {"total": 600_000},
            "metacritic": {"score": 96},
        }
    )
    cn = _wrap({"price_overview": {"initial": 29800, "currency": "CNY"}})
    hk = _wrap({"price_overview": {"initial": 41800, "currency": "HKD"}})

    row = parse_appdetails(1245620, us, cn=cn, hk=hk)
    assert row is not None
    assert row.name == "Elden Ring"
    assert row.release_date_iso == date(2022, 2, 25)
    assert row.has_schinese is True
    assert row.has_english is True
    assert row.has_korean is False
    assert row.price_us_cents == 5999
    assert row.price_cn_fen == 29800
    assert row.price_hk_cents == 41800
    assert row.metacritic_score == 96
    assert row.developer == "FromSoftware"


def test_parse_appdetails_returns_none_on_failure() -> None:
    payload = _wrap({}, success=False)
    assert parse_appdetails(123, payload) is None
