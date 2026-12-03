"""The statistics behind every reported number (ADR-011 §7.3, §7.4)."""

from __future__ import annotations

import pytest

from indexa_eval.stats import (
    MINIMUM_FLOOR_MARGIN,
    Interval,
    bootstrap_interval,
    paired_difference,
    regression_floor,
    summarise,
)


def test_a_constant_sample_has_no_uncertainty() -> None:
    interval = bootstrap_interval([0.7] * 20, resamples=500)
    assert interval.low == pytest.approx(0.7)
    assert interval.high == pytest.approx(0.7)
    assert interval.width == 0.0


def test_the_same_seed_reproduces_the_same_interval() -> None:
    sample = [0.0, 1.0, 0.5, 0.25, 0.75, 1.0, 0.0, 0.5]
    first = bootstrap_interval(sample, resamples=2_000, seed=7)
    second = bootstrap_interval(sample, resamples=2_000, seed=7)
    assert first == second


def test_the_interval_brackets_the_mean_and_narrows_with_certainty() -> None:
    sample = [0.0, 1.0, 0.5, 0.25, 0.75, 1.0, 0.0, 0.5]
    interval = bootstrap_interval(sample, resamples=5_000, seed=1)
    mean = sum(sample) / len(sample)
    assert interval.low < mean < interval.high
    assert interval.half_width > 0


def test_summarise_reports_the_point_estimate_and_its_count() -> None:
    summary = summarise([0.5, 1.0], resamples=100)
    assert summary is not None
    assert summary.point == pytest.approx(0.75)
    assert summary.count == 2
    assert summarise([]) is None


def test_a_bootstrap_needs_at_least_one_observation() -> None:
    with pytest.raises(ValueError):
        bootstrap_interval([])
    with pytest.raises(ValueError):
        bootstrap_interval([0.5], resamples=0)


def test_a_uniformly_better_candidate_has_an_interval_above_zero() -> None:
    baseline = [0.1] * 20
    candidate = [0.9] * 20
    interval = paired_difference(baseline, candidate, resamples=2_000)
    assert interval.excludes_zero()
    assert interval.low == pytest.approx(0.8)
    assert interval.high == pytest.approx(0.8)


def test_an_identical_rerun_does_not_exclude_zero() -> None:
    sample = [0.1, 0.4, 0.9, 0.6]
    interval = paired_difference(sample, list(sample), resamples=500)
    assert interval == Interval(0.0, 0.0)
    assert not interval.excludes_zero()


def test_paired_samples_must_pair_up() -> None:
    with pytest.raises(ValueError):
        paired_difference([0.1, 0.2], [0.1])


def test_the_floor_uses_two_points_when_the_interval_is_narrow() -> None:
    point, half_width = 0.9, 0.005
    floor = regression_floor(point, Interval(0.9 - half_width, 0.9 + half_width))
    assert MINIMUM_FLOOR_MARGIN == 0.02
    assert floor == pytest.approx(0.88)


def test_the_floor_follows_a_wide_interval() -> None:
    floor = regression_floor(0.75, Interval(0.67, 0.83))
    assert floor == pytest.approx(0.67)
