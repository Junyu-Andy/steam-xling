from __future__ import annotations

from steam_xling.enrich.opencritic import _flatten_game, best_match


def test_best_match_picks_closest_above_threshold() -> None:
    hits = [
        {"id": 1, "name": "Elden Ring"},
        {"id": 2, "name": "Elden Ring: Shadow of the Erdtree"},
    ]
    pick = best_match("Elden Ring", hits)
    assert pick is not None
    rec, score = pick
    assert rec["id"] == 1
    assert score >= 90


def test_best_match_rejects_low_confidence() -> None:
    hits = [{"id": 99, "name": "Some Totally Unrelated Game"}]
    assert best_match("Hollow Knight: Silksong", hits) is None


def test_best_match_empty_input() -> None:
    assert best_match("anything", []) is None


def test_flatten_game_coerces_floats() -> None:
    payload = {"topCriticScore": 87.4, "numReviews": 42, "percentRecommended": 91.2}
    out = _flatten_game(payload)
    assert out["opencritic_top_score"] == 87
    assert out["opencritic_num_reviews"] == 42
    assert out["opencritic_percent_recommended"] == 91


def test_flatten_game_handles_missing_fields() -> None:
    out = _flatten_game({})
    assert out == {
        "opencritic_top_score": None,
        "opencritic_num_reviews": None,
        "opencritic_percent_recommended": None,
    }
