from collections.abc import Callable
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from zoneinfo import ZoneInfo

import pytest

from dappydogs_chatbot_api.application.activity_statistics import (
    ActivityPeriodFactory,
    ActivityStatisticsCalculator,
)
from dappydogs_chatbot_api.domain.activity import RoutePeriod, WalkRecord
from dappydogs_chatbot_api.domain.activity_statistics import ActivitySummary


def period() -> RoutePeriod:
    return RoutePeriod(
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 2, 1, tzinfo=UTC),
    )


def test_historical_periods_distinguish_calendar_year_and_rolling_window() -> None:
    now = datetime(2028, 2, 29, 12, tzinfo=UTC)
    factory = ActivityPeriodFactory(ZoneInfo("UTC"), lambda: now)
    assert factory.previous_year() == RoutePeriod(
        datetime(2027, 1, 1, tzinfo=UTC), datetime(2028, 1, 1, tzinfo=UTC)
    )
    assert factory.last_two_years() == RoutePeriod(datetime(2026, 2, 28, 12, tzinfo=UTC), now)


def walk(day: int, duration: int, distance: str) -> WalkRecord:
    return WalkRecord(
        started_at=datetime(2026, 1, day, 12, tzinfo=UTC),
        duration_seconds=duration,
        distance_meters=Decimal(distance),
    )


def test_summarizes_totals_and_exact_averages() -> None:
    summary = ActivityStatisticsCalculator().summarize(
        [walk(2, 600, "1000.5"), walk(3, 900, "2000.5")],
        period(),
    )

    assert summary.walk_count == 2
    assert summary.total_distance_meters == Decimal("3001.0")
    assert summary.total_duration_seconds == 1_500
    assert summary.average_distance_meters == Decimal("1500.5")
    assert summary.average_duration_seconds == Decimal("750")
    assert not summary.is_empty


def test_empty_period_is_explicit_and_never_divides_by_zero() -> None:
    summary = ActivityStatisticsCalculator().summarize([], period())

    assert summary.walk_count == 0
    assert summary.total_distance_meters == 0
    assert summary.total_duration_seconds == 0
    assert summary.average_distance_meters is None
    assert summary.average_duration_seconds is None
    assert summary.is_empty


def test_rejects_records_outside_the_requested_half_open_period() -> None:
    outside = WalkRecord(
        started_at=period().end,
        duration_seconds=60,
        distance_meters=Decimal(1),
    )

    with pytest.raises(ValueError, match="summarized period"):
        ActivityStatisticsCalculator().summarize([outside], period())


def test_includes_a_record_at_the_exact_start_boundary() -> None:
    at_start = WalkRecord(
        started_at=period().start,
        duration_seconds=60,
        distance_meters=Decimal(1),
    )

    summary = ActivityStatisticsCalculator().summarize([at_start], period())

    assert summary.walk_count == 1


def test_comparison_exposes_differences_and_zero_baseline_semantics() -> None:
    calculator = ActivityStatisticsCalculator()
    current = calculator.summarize([walk(2, 600, "1000")], period())
    baseline = calculator.summarize([], period())

    comparison = calculator.compare(current, baseline)

    assert comparison.walk_count_difference == 1
    assert comparison.distance_difference_meters == 1_000
    assert comparison.duration_difference_seconds == 600
    assert comparison.walk_count_change_percent is None
    assert comparison.distance_change_percent is None
    assert comparison.duration_change_percent is None


def test_decimal_results_do_not_depend_on_the_callers_decimal_context() -> None:
    calculator = ActivityStatisticsCalculator()

    with localcontext() as context:
        context.prec = 3
        summary = calculator.summarize(
            [walk(2, 1, "1"), walk(3, 1, "0"), walk(4, 1, "0")],
            period(),
        )

    assert summary.average_distance_meters == Decimal("0.3333333333333333333333333333")


def test_summary_rejects_an_internally_inconsistent_empty_result() -> None:
    with pytest.raises(ValueError, match="empty summary"):
        ActivitySummary(
            period=period(),
            walk_count=0,
            total_distance_meters=Decimal(1),
            total_duration_seconds=0,
            average_distance_meters=None,
            average_duration_seconds=None,
        )


@pytest.mark.parametrize(
    ("clock_value", "expected_start"),
    [
        (
            datetime(2026, 1, 1, 10, tzinfo=UTC),
            datetime(2025, 12, 28, 23, tzinfo=UTC),
        ),
        (
            datetime(2026, 3, 29, 10, tzinfo=UTC),
            datetime(2026, 3, 22, 23, tzinfo=UTC),
        ),
    ],
)
def test_current_week_starts_on_local_monday_across_year_and_dst_boundaries(
    clock_value: datetime,
    expected_start: datetime,
) -> None:
    factory = ActivityPeriodFactory(
        ZoneInfo("Europe/Madrid"),
        _clock(clock_value),
    )

    selected = factory.current_week()

    assert selected.start == expected_start
    assert selected.end == clock_value


def test_current_month_uses_local_calendar_boundaries() -> None:
    now = datetime(2026, 4, 15, 10, tzinfo=UTC)
    factory = ActivityPeriodFactory(ZoneInfo("Europe/Madrid"), _clock(now))

    selected = factory.current_month()

    assert selected.start == datetime(2026, 3, 31, 22, tzinfo=UTC)
    assert selected.end == now


def test_previous_week_is_the_complete_local_week_before_the_current_one() -> None:
    now = datetime(2026, 4, 15, 10, tzinfo=UTC)
    factory = ActivityPeriodFactory(ZoneInfo("Europe/Madrid"), _clock(now))

    selected = factory.previous_week()

    assert selected.start == datetime(2026, 4, 5, 22, tzinfo=UTC)
    assert selected.end == datetime(2026, 4, 12, 22, tzinfo=UTC)


def test_previous_month_crosses_the_year_boundary() -> None:
    now = datetime(2026, 1, 15, 10, tzinfo=UTC)
    factory = ActivityPeriodFactory(ZoneInfo("Europe/Madrid"), _clock(now))

    selected = factory.previous_month()

    assert selected.start == datetime(2025, 11, 30, 23, tzinfo=UTC)
    assert selected.end == datetime(2025, 12, 31, 23, tzinfo=UTC)


def test_period_factory_rejects_a_naive_clock() -> None:
    factory = ActivityPeriodFactory(
        ZoneInfo("Europe/Madrid"),
        _clock(datetime(2026, 1, 1)),
    )

    with pytest.raises(ValueError, match="timezone-aware"):
        factory.current_week()


def _clock(value: datetime) -> Callable[[], datetime]:
    return lambda: value
