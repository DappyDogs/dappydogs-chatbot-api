from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone

import pytest

from dappydogs_chatbot_api.application.usage import InMemoryDailyUsageLimiter
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal


def principal(uid: str) -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(uid=uid, app_id="test-app")


def test_daily_limiter_is_scoped_by_authenticated_uid() -> None:
    limiter = InMemoryDailyUsageLimiter(1)

    assert limiter.try_consume(principal("first")) is True
    assert limiter.try_consume(principal("first")) is False
    assert limiter.try_consume(principal("second")) is True


def test_daily_limiter_resets_at_configured_local_midnight() -> None:
    current_time = [datetime(2026, 1, 1, 22, 59, tzinfo=UTC)]
    limiter = InMemoryDailyUsageLimiter(
        1,
        timezone=timezone(timedelta(hours=1)),
        clock=lambda: current_time[0],
    )

    assert limiter.try_consume(principal("user")) is True
    assert limiter.try_consume(principal("user")) is False
    current_time[0] = datetime(2026, 1, 1, 23, 0, tzinfo=UTC)
    assert limiter.try_consume(principal("user")) is True


def test_daily_limiter_reserves_atomically_under_concurrency() -> None:
    limiter = InMemoryDailyUsageLimiter(5)

    with ThreadPoolExecutor(max_workers=20) as executor:
        results = tuple(executor.map(lambda _: limiter.try_consume(principal("user")), range(20)))

    assert sum(results) == 5


def test_daily_limiter_rejects_naive_clock_values() -> None:
    limiter = InMemoryDailyUsageLimiter(1, clock=lambda: datetime(2026, 1, 1))

    with pytest.raises(ValueError, match="timezone-aware"):
        limiter.try_consume(principal("user"))


@pytest.mark.parametrize("limit", [0, -1])
def test_daily_limiter_rejects_non_positive_limits(limit: int) -> None:
    with pytest.raises(ValueError):
        InMemoryDailyUsageLimiter(limit)
