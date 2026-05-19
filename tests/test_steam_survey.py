from __future__ import annotations

from datetime import date

from steam_xling.enrich.steam_survey import _months, parse_language_table


def test_months_inclusive() -> None:
    out = list(_months(date(2024, 11, 1), date(2025, 2, 15)))
    assert out == [(2024, 11), (2024, 12), (2025, 1), (2025, 2)]


def test_parse_language_table_header_strategy() -> None:
    html = """
    <html><body>
      <h2>Language</h2>
      <table>
        <tr><th>Language</th><th>Percentage</th><th>Change</th></tr>
        <tr><td>English</td><td>43.21%</td><td>+0.10%</td></tr>
        <tr><td>Simplified Chinese</td><td>32.10%</td><td>-0.05%</td></tr>
      </table>
    </body></html>
    """
    rows = parse_language_table(html)
    assert rows["English"] == 43.21
    assert rows["Simplified Chinese"] == 32.10


def test_parse_language_table_fallback_strategy() -> None:
    # No 'Language' header; should fall through to the heuristic.
    html = """
    <html><body>
      <table>
        <tr><td>Foo</td><td>1.00%</td></tr>
      </table>
      <table>
        <tr><td>English</td><td>40.00%</td></tr>
        <tr><td>Simplified Chinese</td><td>30.00%</td></tr>
      </table>
    </body></html>
    """
    rows = parse_language_table(html)
    assert rows["English"] == 40.0
    assert rows["Simplified Chinese"] == 30.0
