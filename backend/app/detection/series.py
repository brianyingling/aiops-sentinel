"""Time series as the rules see them, and the arithmetic they share."""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

Point = tuple[float, float]  # (unix seconds, value)


@dataclass(frozen=True)
class Series:
    labels: Mapping[str, str]
    points: tuple[Point, ...]  # ascending by time

    def within(self, start: float, end: float) -> list[Point]:
        """Points with start < t <= end."""
        return [(t, v) for t, v in self.points if start < t <= end]


def from_prometheus_matrix(result: Sequence[Mapping]) -> list[Series]:
    """Convert the `data.result` of a Prometheus range query (resultType "matrix").

    Values arrive as strings. NaN and infinite values (e.g. a ratio over zero requests) are
    dropped, so a rule sees a gap rather than a number it can't compare.
    """
    series = []
    for item in result:
        points = []
        for t, raw in item["values"]:
            value = float(raw)
            if math.isfinite(value):
                points.append((float(t), value))
        series.append(Series(labels=dict(item["metric"]), points=tuple(points)))
    return series


def total(series: Iterable[Series], start: float, end: float) -> float:
    """Sum of every point in (start, end] across the given series."""
    return sum(v for s in series for _, v in s.within(start, end))


def median(values: Sequence[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def histogram_quantile(q: float, buckets: Mapping[float, float]) -> float | None:
    """The q-quantile of a cumulative histogram ({upper bound: count}), as Prometheus computes it.

    Linear interpolation inside the bucket that holds the rank. The first bucket's lower bound is
    0. A rank in the +Inf bucket returns the highest finite bound. Counts are made monotonic first,
    because `increase()` extrapolation can leave a bucket slightly below the one before it.
    Returns None without observations or without a +Inf bucket.
    """
    if not buckets or math.inf not in buckets:
        return None
    bounds = sorted(buckets)
    counts, running = [], 0.0
    for bound in bounds:
        running = max(running, buckets[bound])
        counts.append(running)
    observations = counts[-1]
    if observations <= 0:
        return None
    rank = q * observations
    index = next(i for i, count in enumerate(counts) if count >= rank)
    if bounds[index] == math.inf:
        return bounds[-2] if len(bounds) > 1 else None
    lower = bounds[index - 1] if index > 0 else 0.0
    below = counts[index - 1] if index > 0 else 0.0
    in_bucket = counts[index] - below
    if in_bucket <= 0:
        return bounds[index]
    return lower + (bounds[index] - lower) * (rank - below) / in_bucket
