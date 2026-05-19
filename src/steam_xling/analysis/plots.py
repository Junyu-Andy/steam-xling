"""Figure generators for ANALYSIS_PLAN.md §15.

Each function returns a matplotlib Figure. The notebook handles display + save.
Matplotlib / seaborn are soft deps (install with `pip install -e .[analysis]`).
"""

from __future__ import annotations

from typing import Any

import polars as pl

from steam_xling.analysis.metrics import bootstrap_median_ci
from steam_xling.analysis.trajectories import TrajectoryClusters

# Return type for every helper here. Could be `matplotlib.figure.Figure` when
# the [analysis] extra is installed, but we keep it Any so mypy --strict passes
# in environments without matplotlib stubs.
Figure = Any


def _mpl() -> Any:
    try:
        import matplotlib.pyplot as plt

        return plt
    except ImportError as e:
        raise ImportError(
            "plotting helpers need matplotlib. Install with: pip install -e .[analysis]"
        ) from e


def yearly_median_gap(
    wide: pl.DataFrame,
    *,
    gap_col: str = "gap_en_zh",
    year_col: str = "release_year",
    min_games_per_year: int = 5,
    n_boot: int = 2000,
) -> Figure:
    """F1: yearly median gap with bootstrapped 95% CI ribbon (§6.1)."""
    plt = _mpl()
    if wide.is_empty() or gap_col not in wide.columns:
        fig, ax = plt.subplots()
        ax.text(0.5, 0.5, "no data", ha="center", va="center", transform=ax.transAxes)
        return fig

    rows = []
    for year in sorted({int(y) for y in wide[year_col].drop_nulls().to_list()}):
        sub = wide.filter(pl.col(year_col) == year)[gap_col].drop_nulls().to_list()
        if len(sub) < min_games_per_year:
            continue
        med, lo, hi = bootstrap_median_ci(sub, n_boot=n_boot)
        rows.append({"year": year, "median": med, "lo": lo, "hi": hi, "n": len(sub)})

    fig, ax = plt.subplots(figsize=(10, 5))
    if not rows:
        ax.text(0.5, 0.5, "no eligible years", ha="center", va="center", transform=ax.transAxes)
        return fig

    df = pl.DataFrame(rows)
    ax.plot(df["year"], df["median"], marker="o", color="C0", label="median gap")
    ax.fill_between(df["year"], df["lo"], df["hi"], alpha=0.25, color="C0", label="95% CI")
    ax.axhline(0, color="grey", linestyle="--", linewidth=1)
    ax.set_xlabel("Release year")
    ax.set_ylabel("Median (p_en - p_zh) across games")
    ax.set_title("Cross-language positive-rate gap by release year (F1)")
    for _, r in enumerate(rows):
        ax.annotate(
            f"n={r['n']}",
            (r["year"], r["median"]),
            xytext=(0, 8),
            textcoords="offset points",
            fontsize=8,
            ha="center",
        )
    ax.legend()
    fig.tight_layout()
    return fig


def language_scatter_panel(
    wide: pl.DataFrame,
    *,
    x: str = "p_tchinese",
    y: str = "p_schinese",
    z: str = "p_english",
) -> Figure:
    """F2: 3-panel scatter — zh-vs-tw, zh-vs-en, tw-vs-en (§5.3)."""
    plt = _mpl()
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    pairs = [(x, y, "zh-Hans vs zh-Hant"), (z, y, "en vs zh-Hans"), (z, x, "en vs zh-Hant")]
    for ax, (a, b, title) in zip(axes, pairs, strict=True):
        if a not in wide.columns or b not in wide.columns:
            ax.text(
                0.5, 0.5, f"missing {a} or {b}", ha="center", va="center", transform=ax.transAxes
            )
            continue
        sub = wide.drop_nulls([a, b])
        if sub.height == 0:
            ax.text(
                0.5, 0.5, "no overlapping data", ha="center", va="center", transform=ax.transAxes
            )
            continue
        ax.scatter(sub[a], sub[b], alpha=0.5, s=12)
        ax.plot([0, 1], [0, 1], "k--", linewidth=1)
        ax.set_xlim(0, 1)
        ax.set_ylim(0, 1)
        ax.set_xlabel(a)
        ax.set_ylabel(b)
        ax.set_title(f"{title}  (n={sub.height})")
    fig.suptitle("Per-language positive-rate scatter (F2)")
    fig.tight_layout()
    return fig


def forest_plot_tier1(
    wide_tier1: pl.DataFrame,
    *,
    gap_col: str = "gap_en_zh",
    label_col: str = "name",
) -> Figure:
    """F3: forest plot of Tier 1 gaps, sorted descending."""
    plt = _mpl()
    if wide_tier1.is_empty() or gap_col not in wide_tier1.columns:
        fig, ax = plt.subplots()
        ax.text(0.5, 0.5, "no tier-1 data", ha="center", va="center", transform=ax.transAxes)
        return fig

    sub = wide_tier1.drop_nulls([gap_col]).sort(gap_col, descending=False)
    labels = (
        sub[label_col].to_list()
        if label_col in sub.columns
        else [str(a) for a in sub["app_id"].to_list()]
    )
    values = sub[gap_col].to_list()

    fig, ax = plt.subplots(figsize=(8, max(4, 0.3 * len(values))))
    y_pos = range(len(values))
    colors = ["C3" if v > 0 else "C0" for v in values]
    ax.barh(list(y_pos), values, color=colors, alpha=0.7)
    ax.set_yticks(list(y_pos))
    ax.set_yticklabels(labels, fontsize=9)
    ax.axvline(0, color="grey", linestyle="--", linewidth=1)
    ax.set_xlabel("p_en - p_zh")
    ax.set_title("Tier 1 cross-language gap (F3)")
    fig.tight_layout()
    return fig


def trajectory_centroids(
    clusters: TrajectoryClusters,
) -> Figure:
    """F6: per-cluster centroid trajectories (§11.2).

    Centroids are in standardized (z-score) units — useful for relative shape
    comparison, not for raw gap magnitudes.
    """
    plt = _mpl()
    fig, ax = plt.subplots(figsize=(10, 6))
    if clusters.centroids.size == 0:
        ax.text(0.5, 0.5, "no trajectory data", ha="center", va="center", transform=ax.transAxes)
        return fig

    counts: dict[int, int] = {}
    for lbl in clusters.labels:
        counts[lbl] = counts.get(lbl, 0) + 1

    for k, centroid in enumerate(clusters.centroids):
        ax.plot(clusters.windows, centroid, marker="o", label=f"Cluster {k} (n={counts.get(k, 0)})")
    ax.set_xlabel("Time since release")
    ax.set_ylabel("Standardized gap")
    ax.set_title("Trajectory clusters: how the gap evolves (F6)")
    ax.legend()
    ax.axhline(0, color="grey", linestyle="--", linewidth=1)
    fig.tight_layout()
    return fig


def topic_logratio_bar(
    topic_table: pl.DataFrame,
    *,
    topic_col: str = "topic_label",
    log_ratio_col: str = "log_ratio",
    n_top: int = 15,
) -> Figure:
    """F7: log(zh_share / en_share) per topic, top-n by absolute magnitude.

    `topic_table` must have columns (topic_label, log_ratio). Build it from the
    BERTopic output yourself; this helper just renders.
    """
    plt = _mpl()
    if topic_table.is_empty():
        fig, ax = plt.subplots()
        ax.text(0.5, 0.5, "no topics", ha="center", va="center", transform=ax.transAxes)
        return fig

    sub = (
        topic_table.with_columns(abs_lr=pl.col(log_ratio_col).abs())
        .sort("abs_lr", descending=True)
        .head(n_top)
        .sort(log_ratio_col, descending=False)
    )
    fig, ax = plt.subplots(figsize=(9, max(4, 0.35 * sub.height)))
    colors = ["C3" if v > 0 else "C0" for v in sub[log_ratio_col].to_list()]
    ax.barh(sub[topic_col].to_list(), sub[log_ratio_col].to_list(), color=colors, alpha=0.7)
    ax.axvline(0, color="grey", linestyle="--", linewidth=1)
    ax.set_xlabel("log(zh share / en share)   — positive = over-represented in zh-Hans")
    ax.set_title("Topic over-representation by language (F7)")
    fig.tight_layout()
    return fig


def burst_timeline(
    bursts: pl.DataFrame,
    *,
    app_ids: list[int] | None = None,
) -> Figure:
    """F8: per-game daily-negative count with detected bursts highlighted."""
    plt = _mpl()
    if bursts.is_empty():
        fig, ax = plt.subplots()
        ax.text(0.5, 0.5, "no burst data", ha="center", va="center", transform=ax.transAxes)
        return fig

    ids = app_ids or sorted({int(a) for a in bursts["app_id"].unique().to_list()})[:3]
    n = len(ids)
    fig, axes = plt.subplots(n, 1, figsize=(11, 3 * n), squeeze=False, sharex=False)
    for i, app_id in enumerate(ids):
        ax = axes[i, 0]
        sub = bursts.filter(pl.col("app_id") == app_id).sort("date")
        ax.plot(sub["date"], sub["n"], color="C0", linewidth=1, label="daily negatives")
        if "is_burst" in sub.columns:
            burst_rows = sub.filter(pl.col("is_burst"))
            if burst_rows.height:
                ax.scatter(
                    burst_rows["date"],
                    burst_rows["n"],
                    color="C3",
                    zorder=5,
                    label="detected burst",
                )
        ax.set_title(f"app_id={app_id}")
        ax.set_ylabel("count")
        ax.legend(loc="upper left", fontsize=8)
    fig.suptitle("Simplified Chinese negative-review burst timeline (F8)")
    fig.tight_layout()
    return fig


def language_share_timeseries(
    share: pl.DataFrame,
    *,
    languages: tuple[str, ...] = (
        "Simplified Chinese",
        "English",
        "Russian",
        "Spanish - Spain",
    ),
) -> Figure:
    """Sanity-check timeseries used in the def-of-done notebook."""
    plt = _mpl()
    fig, ax = plt.subplots(figsize=(11, 5))
    if share.is_empty():
        ax.text(
            0.5, 0.5, "no hardware-survey data", ha="center", va="center", transform=ax.transAxes
        )
        return fig

    for lang in languages:
        sub = share.filter(pl.col("language") == lang).sort("snapshot_date")
        if sub.height == 0:
            continue
        ax.plot(sub["snapshot_date"], sub["share_pct"], marker=".", label=lang, linewidth=1)
    ax.set_xlabel("Snapshot date")
    ax.set_ylabel("Share of Steam users (%)")
    ax.set_title("Steam Hardware Survey: language share over time")
    ax.legend()
    fig.tight_layout()
    return fig
