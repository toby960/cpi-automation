"""Pure reporting arithmetic (no database). Decimal for money; explicit sample sizes so a
rate is never shown when there is too little data to mean anything (CLAUDE.md §13 Phase 9)."""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import ROUND_HALF_UP, Decimal
from statistics import median

ZERO = Decimal("0")
AGING_BUCKETS = ("current", "days_1_30", "days_31_60", "days_61_90", "days_over_90", "no_due_date")
MIN_SAMPLE = 5  # below this, rates and averages are reported as "insufficient data"


def aging_bucket(due: date | None, as_of: date) -> str:
    """Days past due on ``as_of``. Not yet due (or due today) is ``current``."""
    if due is None:
        return "no_due_date"
    overdue = (as_of - due).days
    if overdue <= 0:
        return "current"
    if overdue <= 30:
        return "days_1_30"
    if overdue <= 60:
        return "days_31_60"
    if overdue <= 90:
        return "days_61_90"
    return "days_over_90"


def empty_buckets() -> dict[str, Decimal]:
    return dict.fromkeys(AGING_BUCKETS, ZERO)


@dataclass(frozen=True)
class Rate:
    numerator: int
    denominator: int
    min_sample: int = MIN_SAMPLE

    @property
    def sufficient(self) -> bool:
        return self.denominator >= self.min_sample

    @property
    def percent(self) -> Decimal | None:
        if not self.sufficient or self.denominator == 0:
            return None
        return pct(Decimal(self.numerator), Decimal(self.denominator))


def pct(part: Decimal, whole: Decimal) -> Decimal | None:
    """Percentage to one decimal place, or None when the whole is zero."""
    if whole == ZERO:
        return None
    return (part * 100 / whole).quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Durations:
    count: int
    median_hours: Decimal | None
    average_hours: Decimal | None
    sufficient: bool


def durations(
    pairs: Iterable[tuple[datetime, datetime]], min_sample: int = MIN_SAMPLE
) -> Durations:
    """Hours between start and end for each pair (negative spans are ignored as bad data)."""
    hours = [(end - start).total_seconds() / 3600 for start, end in pairs if end >= start]
    if not hours:
        return Durations(0, None, None, False)
    q = Decimal("0.1")
    return Durations(
        len(hours),
        Decimal(str(median(hours))).quantize(q, rounding=ROUND_HALF_UP),
        Decimal(str(sum(hours) / len(hours))).quantize(q, rounding=ROUND_HALF_UP),
        len(hours) >= min_sample,
    )


def iso_week(d: date | datetime) -> str:
    year, week, _ = d.isocalendar()
    return f"{year}-W{week:02d}"


def age_bucket_hours(hours: float) -> str:
    if hours < 24:
        return "under_1_day"
    if hours < 48:
        return "days_1_2"
    if hours < 120:
        return "days_2_5"
    return "over_5_days"


AGE_BUCKETS = ("under_1_day", "days_1_2", "days_2_5", "over_5_days")


def total(values: Sequence[Decimal]) -> Decimal:
    return sum(values, ZERO)
