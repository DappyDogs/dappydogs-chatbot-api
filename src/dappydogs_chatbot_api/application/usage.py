from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, tzinfo
from enum import StrEnum
from threading import RLock
from typing import Protocol

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal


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


class UnlimitedUsageLimiter:
    def try_consume(self, principal: AuthenticatedPrincipal) -> bool:
        del principal
        return True


class InMemoryDailyUsageLimiter:
    def __init__(
        self,
        limit: int,
        *,
        timezone: tzinfo = UTC,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if limit < 1:
            raise ValueError("limit must be positive")
        self._limit = limit
        self._timezone = timezone
        self._clock = clock
        self._windows: dict[str, _UsageWindow] = {}
        self._lock = RLock()

    def try_consume(self, principal: AuthenticatedPrincipal) -> bool:
        now = self._clock()
        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("clock must return a timezone-aware datetime")
        current_day = now.astimezone(self._timezone).date()
        with self._lock:
            window = self._windows.get(principal.uid)
            if window is None or window.day != current_day:
                self._windows[principal.uid] = _UsageWindow(current_day, 1)
                return True
            if window.consumed >= self._limit:
                return False
            window.consumed += 1
            return True
