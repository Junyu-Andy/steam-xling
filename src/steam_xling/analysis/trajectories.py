"""Phase 6 (§11) — per-game trajectory matrix + k-means clustering."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import polars as pl

if TYPE_CHECKING:
    import numpy as np

WINDOW_ORDER: tuple[str, ...] = ("T+7d", "T+14d", "T+30d", "T+90d", "T+180d", "T+365d")


def trajectory_matrix(
    snapshots: pl.DataFrame,
    *,
    lang_a: str = "english",
    lang_b: str = "schinese",
    windows: tuple[str, ...] = WINDOW_ORDER,
) -> pl.DataFrame:
    """One row per app_id, one column per window holding (p_a - p_b) at that window."""
    if snapshots.is_empty():
        return pl.DataFrame()

    sub = (
        snapshots.filter(pl.col("language").is_in([lang_a, lang_b]))
        .with_columns(p=pl.col("n_positive") / pl.col("n_reviews"))
        .pivot(
            values="p",
            index=["app_id", "window_label"],
            on="language",
            aggregate_function="first",
        )
    )
    if lang_a not in sub.columns or lang_b not in sub.columns:
        return pl.DataFrame()

    sub = sub.with_columns(gap=pl.col(lang_a) - pl.col(lang_b))
    return sub.pivot(
        values="gap",
        index="app_id",
        on="window_label",
        aggregate_function="first",
    ).select(["app_id", *[w for w in windows if w in sub["window_label"].unique().to_list()]])


@dataclass(frozen=True)
class TrajectoryClusters:
    labels: list[int]
    centroids: "np.ndarray"  # noqa: UP037
    app_ids: list[int]
    windows: list[str]


def cluster_trajectories(
    traj: pl.DataFrame,
    *,
    k: int = 3,
    random_state: int = 42,
) -> TrajectoryClusters:
    """K-means over each game's gap trajectory. Drops rows with any null window.

    sklearn is a soft dep (under the [analysis] extra). Raises with a helpful
    install hint if it's missing.
    """
    try:
        import numpy as np
        from sklearn.cluster import KMeans
        from sklearn.preprocessing import StandardScaler
    except ImportError as e:
        raise ImportError(
            "cluster_trajectories needs scikit-learn. Install with: pip install -e .[analysis]"
        ) from e

    if traj.is_empty():
        return TrajectoryClusters(labels=[], centroids=np.empty((0, 0)), app_ids=[], windows=[])

    window_cols = [c for c in traj.columns if c != "app_id"]
    complete = traj.drop_nulls(subset=window_cols)
    if complete.height < k:
        return TrajectoryClusters(
            labels=[], centroids=np.empty((0, len(window_cols))), app_ids=[], windows=window_cols
        )

    matrix = complete.select(window_cols).to_numpy()
    scaled = StandardScaler().fit_transform(matrix)
    km = KMeans(n_clusters=k, random_state=random_state, n_init=10).fit(scaled)
    return TrajectoryClusters(
        labels=km.labels_.tolist(),
        centroids=km.cluster_centers_,
        app_ids=complete["app_id"].to_list(),
        windows=window_cols,
    )
