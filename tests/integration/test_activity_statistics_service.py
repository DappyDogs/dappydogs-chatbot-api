from datetime import UTC, datetime
from decimal import Decimal

import pytest

from dappydogs_chatbot_api.application.activity_statistics import (
    ActivityStatisticsCalculator,
    ActivityStatisticsService,
    ActivityStatisticsSourceError,
)
from dappydogs_chatbot_api.domain.activity import (
    RouteCursor,
    RoutePage,
    RoutePageRequest,
    RoutePeriod,
    WalkRecord,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal


def period(month: int) -> RoutePeriod:
    return RoutePeriod(
        datetime(2026, month, 1, tzinfo=UTC),
        datetime(2026, month + 1, 1, tzinfo=UTC),
    )


def record(day: int, *, month: int = 1) -> WalkRecord:
    return WalkRecord(
        started_at=datetime(2026, month, day, tzinfo=UTC),
        duration_seconds=600,
        distance_meters=Decimal("1000"),
    )


class RecordingRepository:
    def __init__(self, pages: tuple[RoutePage, ...]) -> None:
        self._pages = iter(pages)
        self.calls: list[tuple[AuthenticatedPrincipal, RoutePageRequest]] = []

    def list_for(
        self,
        principal: AuthenticatedPrincipal,
        request: RoutePageRequest,
    ) -> RoutePage:
        self.calls.append((principal, request))
        return next(self._pages)


def principal() -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(uid="verified-user", app_id="verified-app")


def test_service_reads_every_authorized_page_without_exposing_source_types() -> None:
    cursor = RouteCursor(datetime(2026, 1, 2, tzinfo=UTC).timestamp(), "route-1")
    repository = RecordingRepository(
        (
            RoutePage((record(2),), (), cursor),
            RoutePage((record(3),), (), None),
        )
    )
    service = ActivityStatisticsService(
        repository,
        ActivityStatisticsCalculator(),
        page_size=1,
    )

    summary = service.summarize(principal(), period(1))

    assert summary.walk_count == 2
    assert summary.total_distance_meters == 2_000
    assert [call[0] for call in repository.calls] == [principal(), principal()]
    assert repository.calls[0][1].cursor is None
    assert repository.calls[1][1].cursor == cursor
    assert all(call[1].period == period(1) for call in repository.calls)


def test_service_compares_two_independently_scoped_periods() -> None:
    repository = RecordingRepository(
        (
            RoutePage((record(2, month=2), record(3, month=2)), (), None),
            RoutePage((record(2),), (), None),
        )
    )
    service = ActivityStatisticsService(repository, ActivityStatisticsCalculator())

    comparison = service.compare(principal(), period(2), period(1))

    assert comparison.walk_count_difference == 1
    assert comparison.walk_count_change_percent == 100
    assert comparison.distance_change_percent == 100
    assert comparison.duration_change_percent == 100


def test_service_rejects_a_repeated_cursor_instead_of_looping() -> None:
    cursor = RouteCursor(datetime(2026, 1, 2, tzinfo=UTC).timestamp(), "route-1")
    repository = RecordingRepository(
        (
            RoutePage((record(2),), (), cursor),
            RoutePage((), (), cursor),
        )
    )
    service = ActivityStatisticsService(repository, ActivityStatisticsCalculator())

    with pytest.raises(ActivityStatisticsSourceError, match="did not advance"):
        service.summarize(principal(), period(1))


def test_service_applies_a_page_safety_limit() -> None:
    cursor = RouteCursor(datetime(2026, 1, 2, tzinfo=UTC).timestamp(), "route-1")
    repository = RecordingRepository((RoutePage((record(2),), (), cursor),))
    service = ActivityStatisticsService(
        repository,
        ActivityStatisticsCalculator(),
        maximum_pages=1,
    )

    with pytest.raises(ActivityStatisticsSourceError, match="safety limit"):
        service.summarize(principal(), period(1))


@pytest.mark.parametrize(
    ("page_size", "maximum_pages"),
    [(0, 1), (501, 1), (True, 1), (1, 0), (1, True)],
)
def test_service_rejects_invalid_pagination_limits(
    page_size: int,
    maximum_pages: int,
) -> None:
    with pytest.raises(ValueError):
        ActivityStatisticsService(
            RecordingRepository(()),
            ActivityStatisticsCalculator(),
            page_size=page_size,
            maximum_pages=maximum_pages,
        )
