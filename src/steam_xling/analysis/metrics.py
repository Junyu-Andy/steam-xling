"""Common metrics used across phases.

* bootstrap_median_ci  -- Phase 1 (§6.1)
* log_odds_ratio        -- Phase 9 (§14.1) robustness metric
* ppp_burden            -- Phase 4 (§9)
* CN_DISPOSABLE_INCOME  -- Phase 4 (§9)
"""

from __future__ import annotations

import math
import random
from collections.abc import Sequence

# China NBS, monthly per-capita disposable income (yuan). 2025/2026 are estimates;
# update from the official 2027 release when available. Document any change in
# the analysis pack manifest before re-running Phase 4.
CN_DISPOSABLE_INCOME_YUAN: dict[int, float] = {
    2015: 1853.0,
    2016: 2034.0,
    2017: 2206.0,
    2018: 2374.0,
    2019: 2520.0,
    2020: 2671.0,
    2021: 2924.0,
    2022: 3105.0,
    2023: 3289.0,
    2024: 3492.0,
    2025: 3650.0,  # estimate
    2026: 3800.0,  # estimate
}


def bootstrap_median_ci(
    values: Sequence[float],
    *,
    n_boot: int = 2000,
    alpha: float = 0.05,
    seed: int | None = 0,
) -> tuple[float, float, float]:
    """Bootstrapped median + (lo, hi) percentile CI.

    Returns (median, lo, hi). Deterministic when `seed` is set.
    """
    arr = list(values)
    n = len(arr)
    if n == 0:
        return (math.nan, math.nan, math.nan)
    rng = random.Random(seed)
    boot = []
    for _ in range(n_boot):
        sample = sorted(rng.choices(arr, k=n))
        # inline median
        mid = n // 2
        boot.append((sample[mid - 1] + sample[mid]) / 2 if n % 2 == 0 else sample[mid])
    boot.sort()
    lo_idx = int(n_boot * (alpha / 2))
    hi_idx = int(n_boot * (1 - alpha / 2)) - 1
    centre = sorted(arr)
    mid = n // 2
    point = (centre[mid - 1] + centre[mid]) / 2 if n % 2 == 0 else centre[mid]
    return (point, boot[lo_idx], boot[hi_idx])


def log_odds_ratio(p_en: float, p_zh: float, *, clip: float = 1e-4) -> float:
    """log(odds_en / odds_zh). Inputs are proportions in (0, 1).

    Values are clipped to [clip, 1-clip] to avoid log(0). Returns NaN if either
    input is NaN.
    """
    if math.isnan(p_en) or math.isnan(p_zh):
        return math.nan
    pe = min(max(p_en, clip), 1 - clip)
    pz = min(max(p_zh, clip), 1 - clip)
    return math.log(pe / (1 - pe)) - math.log(pz / (1 - pz))


def ppp_burden(price_cn_yuan: float | None, release_year: int) -> float | None:
    """China-region price / monthly disposable income in the release year (§9).

    Returns None if the price is missing or the year falls outside the
    hardcoded income table.
    """
    if price_cn_yuan is None:
        return None
    income = CN_DISPOSABLE_INCOME_YUAN.get(release_year)
    if income is None or income <= 0:
        return None
    return price_cn_yuan / income
