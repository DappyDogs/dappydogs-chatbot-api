import logging
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from enum import StrEnum
from threading import RLock
from typing import Protocol

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.ports.subscription import SubscriptionPlan, SubscriptionPlanSource

_LOGGER = logging.getLogger("dappydogs_chatbot_api.usage")


class ConversationEvent(StrEnum):
    SAFETY_INPUT_REFUSED = "safety_input_refused"
    SAFETY_OUTPUT_REFUSED = "safety_output_refused"
    QUOTA_CONSUMED = "quota_consumed"
    QUOTA_REJECTED = "quota_rejected"


type ConversationEventRecorder = Callable[[ConversationEvent], None]


class UsageLimiter(Protocol):
    def try_consume(self, principal: AuthenticatedPrincipal) -> bool: ...


@dataclass(slots=True)
class _UsageWindow:
    day: date
    consumed: int
    premium: bool = False


class UnlimitedUsageLimiter:
    def try_consume(self, principal: AuthenticatedPrincipal) -> bool:
        del principal
        return True


class InMemoryDailyUsageLimiter:
    """Daily turn quota per authenticated uid, with an optional premium tier.

    The subscription plan is only resolved once a user exhausts the standard quota, so
    most turns do not add a read. A premium result is kept until the day changes; a
    standard result is not, so a user who subscribes after reaching the limit can go on.
    If the plan cannot be resolved the standard quota applies.
    """

    def __init__(
        self,
        limit: int,
        *,
        premium_limit: int | None = None,
        plans: SubscriptionPlanSource | None = None,
        timezone: tzinfo = UTC,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be positive")
        resolved_premium_limit = limit if premium_limit is None else premium_limit
        if resolved_premium_limit < limit:
            raise ValueError("premium_limit cannot be lower than limit")
        self._limit = limit
        self._premium_limit = resolved_premium_limit
        self._plans = plans
        self._timezone = timezone
        self._clock = clock
        self._windows: dict[str, _UsageWindow] = {}
        self._lock = RLock()

    def try_consume(self, principal: AuthenticatedPrincipal) -> bool:
        with self._lock:
            consumed = self._consumed_today(principal)
            if consumed < self._limit:
                return self._reserve(principal)
            if self._plans is None or consumed >= self._premium_limit:
                return False
            if self._is_premium_today(principal):
                return self._reserve(principal)
        # Resolve the plan outside the lock so a slow source never blocks other users.
        if self._resolve_plan(principal) is not SubscriptionPlan.PREMIUM:
            return False
        with self._lock:
            if self._consumed_today(principal) >= self._premium_limit:
                return False
            self._reserve(principal)
            self._windows[principal.uid].premium = True
            return True

    def _today(self) -> date:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        return now.astimezone(self._timezone).date()

    def _consumed_today(self, principal: AuthenticatedPrincipal) -> int:
        window = self._windows.get(principal.uid)
        if window is None or window.day != self._today():
            return 0
        return window.consumed

    def _is_premium_today(self, principal: AuthenticatedPrincipal) -> bool:
        window = self._windows.get(principal.uid)
        return window is not None and window.day == self._today() and window.premium

    def _reserve(self, principal: AuthenticatedPrincipal) -> bool:
        current_day = self._today()
        window = self._windows.get(principal.uid)
        if window is None or window.day != current_day:
            self._windows[principal.uid] = _UsageWindow(current_day, 1)
        else:
            window.consumed += 1
        return True

    def _resolve_plan(self, principal: AuthenticatedPrincipal) -> SubscriptionPlan:
        if self._plans is None:
            return SubscriptionPlan.STANDARD
        try:
            return self._plans.plan_for(principal)
        except Exception:
            _LOGGER.warning("subscription_plan_unavailable fallback=standard")
            return SubscriptionPlan.STANDARD
