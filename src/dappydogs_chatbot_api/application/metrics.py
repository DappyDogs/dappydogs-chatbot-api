"""Content-free server telemetry and reproducible daily summaries."""

import hashlib
import hmac
import logging
import re
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from threading import BoundedSemaphore
from typing import Final, Literal, Protocol
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from dappydogs_chatbot_api.domain.conversation import ModelUsage

_LOG = logging.getLogger(__name__)
MAX_METRICS_PERIOD_DAYS = 3660
Outcome = Literal["completed", "unsupported", "safety", "quota", "failed"]
Capability = Literal["profile", "activity", "health", "clarification"]
_TOOLS: Final[dict[str, Capability]] = {
    "get_dog_profile": "profile",
    "get_registered_pets": "profile",
    "get_activity_summary": "activity",
    "compare_activity": "activity",
    "get_walk_record": "activity",
    "query_health_records": "health",
    "propose_health_record": "health",
    "propose_health_update": "health",
    "ask_clarification": "clarification",
}


class ModelIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    provider: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,31}$")
    model: str = Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/-]{0,127}$")


class ModelTotals(ModelIdentity):
    calls: int = Field(ge=1)
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    input_complete_turns: int = Field(ge=0)
    output_complete_turns: int = Field(ge=0)


class TurnEvent(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal[1] = 1
    event_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    subject: str = Field(pattern=r"^[a-f0-9]{64}$")
    day: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    outcome: Outcome
    capabilities: tuple[Capability, ...] = ()
    duration_ms: int = Field(ge=0)
    model_calls: int = Field(ge=0)
    model_identity: ModelIdentity | None = None
    input_tokens: int = Field(ge=0)
    output_tokens: int = Field(ge=0)
    input_complete: bool
    output_complete: bool
    health_write_confirmed: bool = False


class DailyMetrics(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    version: Literal[1] = 1
    day: str
    turns: int
    outcomes: dict[Outcome, int]
    capabilities: dict[Capability, int]
    model_calls: int
    usage_by_model: list[ModelTotals] = Field(default_factory=list)
    input_tokens: int
    output_tokens: int
    input_complete_turns: int
    output_complete_turns: int
    input_complete_turn_tokens: int
    output_complete_turn_tokens: int
    confirmed_health_writes: int


class PeriodMetrics(BaseModel):
    start: date
    end: date
    calendar_days: int
    days_with_summary: int
    turns: int
    outcomes: dict[Outcome, int]
    capabilities: dict[Capability, int]
    model_calls: int
    input_tokens: int
    output_tokens: int
    input_complete_turns: int
    output_complete_turns: int
    input_complete_turn_tokens: int
    output_complete_turn_tokens: int
    confirmed_health_writes: int
    usage_by_model: list[ModelTotals]


def summarize_metrics_period(rows: Iterable[DailyMetrics], start: date, end: date) -> PeriodMetrics:
    if not 1 <= (end - start).days <= MAX_METRICS_PERIOD_DAYS:
        raise ValueError("Invalid metrics period")
    days: dict[date, DailyMetrics] = {}
    for row in rows:
        day = date.fromisoformat(row.day)
        if not start <= day < end or day in days:
            raise ValueError("Unexpected or duplicate daily summary")
        days[day] = row
    outcomes: dict[Outcome, int] = {}
    capabilities: dict[Capability, int] = {}
    models: dict[tuple[str, str], list[ModelTotals]] = {}
    for row in days.values():
        for outcome, count in row.outcomes.items():
            outcomes[outcome] = outcomes.get(outcome, 0) + count
        for capability, count in row.capabilities.items():
            capabilities[capability] = capabilities.get(capability, 0) + count
        for item in row.usage_by_model:
            models.setdefault((item.provider, item.model), []).append(item)
    return PeriodMetrics(
        start=start,
        end=end,
        calendar_days=(end - start).days,
        days_with_summary=len(days),
        turns=sum(row.turns for row in days.values()),
        outcomes=outcomes,
        capabilities=capabilities,
        model_calls=sum(row.model_calls for row in days.values()),
        input_tokens=sum(row.input_tokens for row in days.values()),
        output_tokens=sum(row.output_tokens for row in days.values()),
        input_complete_turns=sum(row.input_complete_turns for row in days.values()),
        output_complete_turns=sum(row.output_complete_turns for row in days.values()),
        input_complete_turn_tokens=sum(row.input_complete_turn_tokens for row in days.values()),
        output_complete_turn_tokens=sum(row.output_complete_turn_tokens for row in days.values()),
        confirmed_health_writes=sum(row.confirmed_health_writes for row in days.values()),
        usage_by_model=[
            ModelTotals(
                provider=provider,
                model=model,
                calls=sum(item.calls for item in items),
                input_tokens=sum(item.input_tokens for item in items),
                output_tokens=sum(item.output_tokens for item in items),
                input_complete_turns=sum(item.input_complete_turns for item in items),
                output_complete_turns=sum(item.output_complete_turns for item in items),
            )
            for (provider, model), items in sorted(models.items())
        ],
    )


class MetricsSink(Protocol):
    def emit(self, event: TurnEvent) -> None: ...


class MetricsStore(MetricsSink, Protocol):
    def events_for(self, day: date) -> Iterable[TurnEvent]: ...

    def save_daily(self, subject: str, daily: DailyMetrics) -> None: ...

    def read_daily(self, subject: str, start: date, end: date) -> Iterable[DailyMetrics]: ...


class BufferedMetricsSink:
    """Bounded best-effort delivery; never waits for storage on a chat turn."""

    def __init__(self, sink: MetricsSink, *, capacity: int = 128) -> None:
        if capacity < 1:
            raise ValueError("Metrics buffer capacity must be positive")
        self._sink = sink
        self._slots = BoundedSemaphore(capacity)
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="chat-metrics")

    def emit(self, event: TurnEvent) -> None:
        if not self._slots.acquire(blocking=False):
            _LOG.warning("chatbot_metrics_buffer_full")
            return
        try:
            self._executor.submit(self._deliver, event)
        except RuntimeError:
            self._slots.release()
            raise

    def _deliver(self, event: TurnEvent) -> None:
        try:
            self._sink.emit(event)
        except Exception:
            _LOG.warning("chatbot_metrics_delivery_failed")
        finally:
            self._slots.release()

    def close(self) -> None:
        self._executor.shutdown(wait=True)


def metrics_subject(secret: bytes, trusted_uid: str) -> str:
    if len(secret) < 32:
        raise ValueError("Metrics key must contain at least 32 bytes")
    return hmac.new(secret, trusted_uid.encode(), hashlib.sha256).hexdigest()


class TurnMetrics:
    def __init__(self) -> None:
        self.outcome: Outcome = "completed"
        self.capabilities: set[Capability] = set()
        self.calls = self.input_tokens = self.output_tokens = 0
        self.input_complete = self.output_complete = True
        self.health_write_confirmed = False

    def tool(self, name: str) -> None:
        if name in _TOOLS:
            self.capabilities.add(_TOOLS[name])

    def usage(self, usage: ModelUsage) -> None:
        self.calls += 1
        self.input_complete &= usage.prompt_tokens is not None
        self.output_complete &= usage.completion_tokens is not None
        self.input_tokens += usage.prompt_tokens or 0
        self.output_tokens += usage.completion_tokens or 0


class MetricsRecorder:
    def __init__(
        self, sink: MetricsSink, *, subject_key: bytes, model_identity: ModelIdentity
    ) -> None:
        metrics_subject(subject_key, "")
        self._sink = sink
        self._key = subject_key
        self._model_identity = model_identity

    def record(self, uid: str, turn: TurnMetrics, duration_ms: int) -> None:
        try:
            self._sink.emit(
                TurnEvent(
                    event_id=uuid4().hex,
                    subject=metrics_subject(self._key, uid),
                    day=datetime.now(UTC).date().isoformat(),
                    outcome=turn.outcome,
                    capabilities=tuple(sorted(turn.capabilities)),
                    duration_ms=duration_ms,
                    model_calls=turn.calls,
                    model_identity=self._model_identity if turn.calls else None,
                    input_tokens=turn.input_tokens,
                    output_tokens=turn.output_tokens,
                    input_complete=turn.input_complete,
                    output_complete=turn.output_complete,
                    health_write_confirmed=turn.health_write_confirmed,
                )
            )
        except Exception:
            _LOG.warning("chatbot_metrics_emission_failed")


def _usage_by_model(events: Iterable[TurnEvent]) -> list[ModelTotals]:
    groups: dict[tuple[str, str], list[TurnEvent]] = {}
    for event in events:
        identity = event.model_identity
        if identity is not None and event.model_calls:
            groups.setdefault((identity.provider, identity.model), []).append(event)
    return [
        ModelTotals(
            provider=provider,
            model=model,
            calls=sum(event.model_calls for event in turns),
            input_tokens=sum(event.input_tokens for event in turns),
            output_tokens=sum(event.output_tokens for event in turns),
            input_complete_turns=sum(event.input_complete for event in turns),
            output_complete_turns=sum(event.output_complete for event in turns),
        )
        for (provider, model), turns in sorted(groups.items())
    ]


def rebuild_metrics_day(store: MetricsStore, day: date) -> int:
    groups: dict[str, list[TurnEvent]] = {}
    seen: set[str] = set()
    day_key = day.isoformat()
    for event in store.events_for(day):
        if event.day == day_key and event.event_id not in seen:
            groups.setdefault(event.subject, []).append(event)
            seen.add(event.event_id)
    for subject, events in groups.items():
        outcomes: dict[Outcome, int] = {}
        capabilities: dict[Capability, int] = {}
        for event in events:
            outcomes[event.outcome] = outcomes.get(event.outcome, 0) + 1
            for capability in set(event.capabilities):
                capabilities[capability] = capabilities.get(capability, 0) + 1
        store.save_daily(
            subject,
            DailyMetrics(
                day=day_key,
                turns=len(events),
                outcomes=outcomes,
                capabilities=capabilities,
                model_calls=sum(event.model_calls for event in events),
                usage_by_model=_usage_by_model(events),
                input_tokens=sum(event.input_tokens for event in events),
                output_tokens=sum(event.output_tokens for event in events),
                input_complete_turns=sum(event.input_complete for event in events),
                output_complete_turns=sum(event.output_complete for event in events),
                input_complete_turn_tokens=sum(
                    event.input_tokens for event in events if event.input_complete
                ),
                output_complete_turn_tokens=sum(
                    event.output_tokens for event in events if event.output_complete
                ),
                confirmed_health_writes=sum(event.health_write_confirmed for event in events),
            ),
        )
    return len(groups)


def valid_subject(subject: str) -> bool:
    return re.fullmatch(r"[a-f0-9]{64}", subject) is not None
