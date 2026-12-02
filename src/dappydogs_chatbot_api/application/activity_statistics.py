from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timedelta
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from zoneinfo import ZoneInfo

from dappydogs_chatbot_api.domain.activity import (
    RoutePageRequest,
    RoutePeriod,
    WalkRecord,
)
from dappydogs_chatbot_api.domain.activity_statistics import (
    ActivityComparison,
    ActivitySummary,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.ports.activity import RouteRepository

Clock = Callable[[], datetime]
ACTIVITY_DECIMAL_CONTEXT = Context(prec=28, rounding=ROUND_HALF_EVEN)


class ActivityPeriodFactory:
    def __init__(self, timezone: ZoneInfo, clock: Clock) -> None:
        self._timezone = timezone
        self._clock = clock

    def current_week(self) -> RoutePeriod:
        local_now = self._local_now()
        local_start = datetime.combine(
            local_now.date() - timedelta(days=local_now.weekday()),
            datetime.min.time(),
            tzinfo=self._timezone,
        )
        return RoutePeriod(local_start, local_now)

    def current_month(self) -> RoutePeriod:
        local_now = self._local_now()
        local_start = datetime(
            local_now.year,
            local_now.month,
            1,
            tzinfo=self._timezone,
        )
        return RoutePeriod(local_start, local_now)

    def _local_now(self) -> datetime:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Clock must return a timezone-aware datetime")
        return now.astimezone(self._timezone)


class ActivityStatisticsCalculator:
    def summarize(
        self,
        records: Iterable[WalkRecord],
        period: RoutePeriod,
    ) -> ActivitySummary:
        walk_count = 0
        total_distance = Decimal(0)
        total_duration = 0
        with localcontext(ACTIVITY_DECIMAL_CONTEXT):
            for record in records:
                if not period.start <= record.started_at < period.end:
                    raise ValueError("Every walk record must belong to the summarized period")
                walk_count += 1
                total_distance += record.distance_meters
                total_duration += record.duration_seconds
            if walk_count == 0:
                average_distance = None
                average_duration = None
            else:
                divisor = Decimal(walk_count)
                average_distance = total_distance / divisor
                average_duration = Decimal(total_duration) / divisor
        return ActivitySummary(
            period=period,
            walk_count=walk_count,
            total_distance_meters=total_distance,
            total_duration_seconds=total_duration,
            average_distance_meters=average_distance,
            average_duration_seconds=average_duration,
        )

    def compare(
        self,
        current: ActivitySummary,
        baseline: ActivitySummary,
    ) -> ActivityComparison:
        return ActivityComparison(
            current=current,
            baseline=baseline,
            walk_count_difference=current.walk_count - baseline.walk_count,
            distance_difference_meters=(
                current.total_distance_meters - baseline.total_distance_meters
            ),
            duration_difference_seconds=(
                current.total_duration_seconds - baseline.total_duration_seconds
            ),
            walk_count_change_percent=_percentage_change(
                Decimal(current.walk_count),
                Decimal(baseline.walk_count),
            ),
            distance_change_percent=_percentage_change(
                current.total_distance_meters,
                baseline.total_distance_meters,
            ),
            duration_change_percent=_percentage_change(
                Decimal(current.total_duration_seconds),
                Decimal(baseline.total_duration_seconds),
            ),
        )


class ActivityStatisticsService:
    def __init__(
        self,
        repository: RouteRepository,
        calculator: ActivityStatisticsCalculator,
        *,
        page_size: int = 500,
        maximum_pages: int = 1_000,
    ) -> None:
        if isinstance(page_size, bool) or not 1 <= page_size <= 500:
            raise ValueError("page_size must be between 1 and 500")
        if isinstance(maximum_pages, bool) or maximum_pages <= 0:
            raise ValueError("maximum_pages must be positive")
        self._repository = repository
        self._calculator = calculator
        self._page_size = page_size
        self._maximum_pages = maximum_pages

    def summarize(
        self,
        principal: AuthenticatedPrincipal,
        period: RoutePeriod,
    ) -> ActivitySummary:
        return self._calculator.summarize(self._records_for(principal, period), period)

    def _records_for(
        self,
        principal: AuthenticatedPrincipal,
        period: RoutePeriod,
    ) -> Iterator[WalkRecord]:
        cursor = None
        seen_cursors = set()
        for _ in range(self._maximum_pages):
            page = self._repository.list_for(
                principal,
                RoutePageRequest(
                    period=period,
                    page_size=self._page_size,
                    cursor=cursor,
                ),
            )
            yield from page.records
            if page.next_cursor is None:
                return
            if page.next_cursor in seen_cursors:
                raise ActivityStatisticsSourceError("Route pagination did not advance")
            seen_cursors.add(page.next_cursor)
            cursor = page.next_cursor
        raise ActivityStatisticsSourceError("Route history exceeded the page safety limit")

    def compare(
        self,
        principal: AuthenticatedPrincipal,
        current_period: RoutePeriod,
        baseline_period: RoutePeriod,
    ) -> ActivityComparison:
        return self._calculator.compare(
            self.summarize(principal, current_period),
            self.summarize(principal, baseline_period),
        )


class ActivityStatisticsSourceError(Exception):
    """Signal incomplete route pagination without exposing source details."""


def _percentage_change(current: Decimal, baseline: Decimal) -> Decimal | None:
    if baseline == 0:
        return None
    with localcontext(ACTIVITY_DECIMAL_CONTEXT):
        return ((current - baseline) / baseline) * 100
