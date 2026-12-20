from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta, timezone

import pytest

from dappydogs_chatbot_api.application.usage import InMemoryDailyUsageLimiter
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.ports.subscription import SubscriptionPlan, SubscriptionSourceError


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


class FakePlans:
    def __init__(self, plan: SubscriptionPlan = SubscriptionPlan.STANDARD) -> None:
        self.plan = plan
        self.calls = 0
        self.error: Exception | None = None

    def plan_for(self, principal: AuthenticatedPrincipal) -> SubscriptionPlan:
        del principal
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.plan


def consume(limiter: InMemoryDailyUsageLimiter, uid: str, times: int) -> int:
    return sum(limiter.try_consume(principal(uid)) for _ in range(times))


def test_standard_plan_stops_at_standard_limit() -> None:
    plans = FakePlans(SubscriptionPlan.STANDARD)
    limiter = InMemoryDailyUsageLimiter(2, premium_limit=5, plans=plans)

    assert consume(limiter, "user", 10) == 2


def test_premium_plan_extends_to_premium_limit() -> None:
    limiter = InMemoryDailyUsageLimiter(
        2, premium_limit=5, plans=FakePlans(SubscriptionPlan.PREMIUM)
    )

    assert consume(limiter, "user", 10) == 5


def test_plan_is_only_read_after_standard_quota_is_used() -> None:
    plans = FakePlans(SubscriptionPlan.PREMIUM)
    limiter = InMemoryDailyUsageLimiter(3, premium_limit=6, plans=plans)

    assert consume(limiter, "user", 3) == 3
    assert plans.calls == 0
    assert consume(limiter, "user", 3) == 3
    assert plans.calls == 1


def test_standard_result_is_not_cached_so_a_new_subscription_applies_at_once() -> None:
    plans = FakePlans(SubscriptionPlan.STANDARD)
    limiter = InMemoryDailyUsageLimiter(1, premium_limit=3, plans=plans)

    assert consume(limiter, "user", 2) == 1
    plans.plan = SubscriptionPlan.PREMIUM
    assert consume(limiter, "user", 5) == 2


def test_premium_result_is_cached_until_the_day_changes() -> None:
    current_time = [datetime(2026, 1, 1, 12, 0, tzinfo=UTC)]
    plans = FakePlans(SubscriptionPlan.PREMIUM)
    limiter = InMemoryDailyUsageLimiter(
        1, premium_limit=4, plans=plans, clock=lambda: current_time[0]
    )

    assert consume(limiter, "user", 4) == 4
    assert plans.calls == 1
    current_time[0] = datetime(2026, 1, 2, 12, 0, tzinfo=UTC)
    assert consume(limiter, "user", 2) == 2
    assert plans.calls == 2


def test_unavailable_plan_source_falls_back_to_standard_limit() -> None:
    plans = FakePlans(SubscriptionPlan.PREMIUM)
    plans.error = SubscriptionSourceError("down")
    limiter = InMemoryDailyUsageLimiter(2, premium_limit=5, plans=plans)

    assert consume(limiter, "user", 5) == 2


def test_premium_tier_is_scoped_by_uid() -> None:
    limiter = InMemoryDailyUsageLimiter(
        1, premium_limit=3, plans=FakePlans(SubscriptionPlan.PREMIUM)
    )

    assert consume(limiter, "first", 5) == 3
    assert consume(limiter, "second", 5) == 3


def test_premium_tier_reserves_atomically_under_concurrency() -> None:
    limiter = InMemoryDailyUsageLimiter(
        2, premium_limit=7, plans=FakePlans(SubscriptionPlan.PREMIUM)
    )

    with ThreadPoolExecutor(max_workers=20) as executor:
        results = tuple(executor.map(lambda _: limiter.try_consume(principal("user")), range(30)))

    assert sum(results) == 7


def test_limiter_rejects_premium_limit_below_standard_limit() -> None:
    with pytest.raises(ValueError, match="premium_limit"):
        InMemoryDailyUsageLimiter(5, premium_limit=4)
