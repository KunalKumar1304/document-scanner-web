"""Deterministic cluster-aware bootstrap confidence intervals."""

from __future__ import annotations

import math
import random
import statistics
from collections import defaultdict
from dataclasses import dataclass
from typing import Any, Callable, Sequence, TypeVar

T = TypeVar("T")


@dataclass(frozen=True)
class BootstrapCIResult:
    """Cluster-aware bootstrap confidence interval summary."""

    point_estimate: float
    ci_low: float | None
    ci_high: float | None
    confidence: float
    n_clusters: int
    n_samples: int
    n_resamples: int
    seed: int
    note: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "point_estimate": self.point_estimate,
            "ci_low": self.ci_low,
            "ci_high": self.ci_high,
            "confidence": self.confidence,
            "n_clusters": self.n_clusters,
            "n_samples": self.n_samples,
            "n_resamples": self.n_resamples,
            "seed": self.seed,
            "note": self.note,
        }


def _percentile(sorted_vals: list[float], p: float) -> float:
    n = len(sorted_vals)
    idx = (n - 1) * p
    lo = math.floor(idx)
    hi = math.ceil(idx)
    if lo == hi:
        return sorted_vals[lo]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (idx - lo)


def clustered_bootstrap_ci(
    items: Sequence[T],
    *,
    value_fn: Callable[[T], float],
    cluster_fn: Callable[[T], str],
    n_resamples: int = 500,
    confidence: float = 0.95,
    seed: int = 42,
) -> BootstrapCIResult:
    """Compute a deterministic cluster-aware bootstrap CI for the mean of `value_fn`.

    Resamples entire clusters (e.g. video clip IDs or duplicate clusters) with replacement
    to avoid overconfident intervals caused by intra-clip autocorrelation.
    """
    if not items:
        raise ValueError("Cannot compute bootstrap CI on empty items.")
    if n_resamples < 1:
        raise ValueError(f"n_resamples must be >= 1, got {n_resamples}.")
    if not (0.0 < confidence < 1.0):
        raise ValueError(f"confidence must be in (0, 1), got {confidence}.")

    clusters: dict[str, list[float]] = defaultdict(list)
    all_vals: list[float] = []
    for item in items:
        v = float(value_fn(item))
        clusters[str(cluster_fn(item))].append(v)
        all_vals.append(v)

    point_est = statistics.fmean(all_vals)
    cluster_keys = sorted(clusters.keys())
    k = len(cluster_keys)

    if k < 2:
        return BootstrapCIResult(
            point_estimate=point_est,
            ci_low=None,
            ci_high=None,
            confidence=confidence,
            n_clusters=k,
            n_samples=len(all_vals),
            n_resamples=0,
            seed=seed,
            note="Insufficient distinct clusters (< 2) for cluster-aware bootstrap CI.",
        )

    rng = random.Random(seed)
    boot_means: list[float] = []
    cluster_lists = [clusters[ck] for ck in cluster_keys]
    for _ in range(n_resamples):
        total = 0.0
        cnt = 0
        for _ in range(k):
            grp = cluster_lists[rng.randrange(k)]
            total += sum(grp)
            cnt += len(grp)
        boot_means.append(total / cnt)

    boot_means.sort()
    alpha = 1.0 - confidence
    return BootstrapCIResult(
        point_estimate=point_est,
        ci_low=_percentile(boot_means, alpha / 2.0),
        ci_high=_percentile(boot_means, 1.0 - alpha / 2.0),
        confidence=confidence,
        n_clusters=k,
        n_samples=len(all_vals),
        n_resamples=n_resamples,
        seed=seed,
        note=None,
    )
