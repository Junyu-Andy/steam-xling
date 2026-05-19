"""Analysis-layer helpers (ANALYSIS_PLAN.md).

This package is opt-in: heavy deps (matplotlib, sklearn, statsmodels) live behind
the `[analysis]` extra. Core pipeline code never imports from here so the smoke
pipeline stays light.

Install with: `pip install -e .[analysis]`
"""

from steam_xling.analysis.manual_codes import load_manual_codes
from steam_xling.analysis.metrics import (
    CN_DISPOSABLE_INCOME_YUAN,
    bootstrap_median_ci,
    log_odds_ratio,
    ppp_burden,
)
from steam_xling.analysis.wide import (
    Pack,
    WideTable,
    build_wide_table,
    load_pack,
    merge_zh_share_at_release,
)

__all__ = [
    "CN_DISPOSABLE_INCOME_YUAN",
    "Pack",
    "WideTable",
    "bootstrap_median_ci",
    "build_wide_table",
    "load_manual_codes",
    "load_pack",
    "log_odds_ratio",
    "merge_zh_share_at_release",
    "ppp_burden",
]
