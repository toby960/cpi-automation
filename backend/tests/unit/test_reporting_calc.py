from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal as D

from app.modules.reporting import calc

AS_OF = date(2026, 12, 3)


def test_aging_bucket_boundaries() -> None:
    def b(days_overdue: int) -> str:
        return calc.aging_bucket(AS_OF - timedelta(days=days_overdue), AS_OF)

    assert b(-10) == "current" and b(0) == "current"
    assert b(1) == "days_1_30" and b(30) == "days_1_30"
    assert b(31) == "days_31_60" and b(60) == "days_31_60"
    assert b(61) == "days_61_90" and b(90) == "days_61_90"
    assert b(91) == "days_over_90"
    assert calc.aging_bucket(None, AS_OF) == "no_due_date"


def test_rate_hides_small_samples() -> None:
    assert calc.Rate(1, 4).percent is None and not calc.Rate(1, 4).sufficient
    assert calc.Rate(1, 5).percent == D("20.0")
    assert calc.Rate(2, 3, min_sample=3).percent == D("66.7")
    assert calc.Rate(0, 0, min_sample=0).percent is None
    assert calc.pct(D("1"), D("0")) is None


def test_durations_median_and_bad_data() -> None:
    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    pairs = [(t0, t0 + timedelta(hours=h)) for h in (1, 2, 3, 10, 20)]
    pairs.append((t0, t0 - timedelta(hours=5)))  # end before start: ignored
    d = calc.durations(pairs)
    assert d.count == 5 and d.median_hours == D("3.0") and d.average_hours == D("7.2")
    assert d.sufficient
    assert calc.durations([]).median_hours is None


def test_week_and_age_buckets() -> None:
    assert calc.iso_week(date(2026, 12, 3)) == "2026-W49"
    assert calc.age_bucket_hours(5) == "under_1_day"
    assert calc.age_bucket_hours(30) == "days_1_2"
    assert calc.age_bucket_hours(100) == "days_2_5"
    assert calc.age_bucket_hours(200) == "over_5_days"
