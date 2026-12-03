"""Bootstrap statistics (ADR-011 §7.3, §7.4).

Fifty queries is a small sample. A one- or two-point difference between runs is
noise, and a report that prints a bare mean invites someone to treat it as a
result. Every number this harness publishes therefore travels with an interval.
"""

from __future__ import annotations

import random
import statistics
from collections.abc import Sequence
from dataclasses import dataclass

DEFAULT_RESAMPLES = 10_000
DEFAULT_CONFIDENCE = 0.95
MINIMUM_FLOOR_MARGIN = 0.02


@dataclass(frozen=True, slots=True)
class Interval:
    """A percentile bootstrap interval around a mean."""

    low: float
    high: float

    @property
    def width(self) -> float:
        return self.high - self.low

    @property
    def half_width(self) -> float:
        return self.width / 2

    def excludes_zero(self) -> bool:
        return self.low > 0 or self.high < 0


@dataclass(frozen=True, slots=True)
class Summary:
    """A point estimate with its interval."""

    point: float
    interval: Interval
    count: int


def _quantile(values: Sequence[float], fraction: float) -> float:
    """Linear-interpolated quantile of an already sorted sequence."""
    if len(values) == 1:
        return values[0]
    position = fraction * (len(values) - 1)
    lower = int(position)
    upper = min(lower + 1, len(values) - 1)
    weight = position - lower
    return values[lower] * (1 - weight) + values[upper] * weight


def bootstrap_interval(
    sample: Sequence[float],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int = 0,
) -> Interval:
    """Percentile bootstrap interval for the mean of ``sample``."""
    if not sample:
        raise ValueError("a bootstrap interval needs at least one observation")
    if resamples <= 0:
        raise ValueError("resamples must be positive")

    if len(sample) == 1:
        return Interval(sample[0], sample[0])

    generator = random.Random(seed)
    size = len(sample)
    means = []
    for _ in range(resamples):
        total = 0.0
        for _ in range(size):
            total += sample[generator.randrange(size)]
        means.append(total / size)
    means.sort()

    tail = (1 - confidence) / 2
    return Interval(_quantile(means, tail), _quantile(means, 1 - tail))


def summarise(
    values: Sequence[float],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int = 0,
) -> Summary | None:
    """Point estimate and interval, or ``None`` when there is nothing to average."""
    if not values:
        return None
    return Summary(
        point=statistics.fmean(values),
        interval=bootstrap_interval(values, resamples=resamples, confidence=confidence, seed=seed),
        count=len(values),
    )


def paired_difference(
    baseline: Sequence[float],
    candidate: Sequence[float],
    *,
    resamples: int = DEFAULT_RESAMPLES,
    confidence: float = DEFAULT_CONFIDENCE,
    seed: int = 0,
) -> Interval:
    """Resample queries and report the interval of ``candidate - baseline``.

    The two sequences are paired: entry *i* is the same query under both
    configurations. A difference is real only when this interval excludes zero.
    """
    if len(baseline) != len(candidate):
        raise ValueError("paired samples must have the same length")
    if not baseline:
        raise ValueError("a paired bootstrap needs at least one observation")

    differences = [b - a for a, b in zip(baseline, candidate, strict=True)]
    return bootstrap_interval(differences, resamples=resamples, confidence=confidence, seed=seed)


def regression_floor(point: float, interval: Interval) -> float:
    """The first-run floor from ADR-011 §7.3.

    ``floor = run1 - max(2 percentage points, 95% CI half-width)``. A later run
    below this fails ``eval-retrieval``. Floors only rise.
    """
    return point - max(MINIMUM_FLOOR_MARGIN, interval.half_width)
