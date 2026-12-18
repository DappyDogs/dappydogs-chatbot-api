import os
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from google.auth.credentials import AnonymousCredentials
from google.cloud.firestore import Client
from pydantic import ValidationError

from dappydogs_chatbot_api.adapters.metrics import FirestoreMetricsStore
from dappydogs_chatbot_api.api.app import create_app
from dappydogs_chatbot_api.api.authentication import require_authenticated_principal
from dappydogs_chatbot_api.application.conversation import (
    ConversationOrchestrator,
    ConversationTurn,
    InMemoryConversationStore,
)
from dappydogs_chatbot_api.application.metrics import (
    BufferedMetricsSink,
    DailyMetrics,
    MetricsRecorder,
    ModelIdentity,
    TurnEvent,
    metrics_subject,
    rebuild_metrics_day,
    summarize_metrics_period,
)
from dappydogs_chatbot_api.application.tools import ToolRegistry
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import ModelResponse, ModelUsage

MODEL = ModelIdentity(provider="openai", model="test-model")


class Store:
    def __init__(self) -> None:
        self.events: list[TurnEvent] = []
        self.days: dict[tuple[str, str], DailyMetrics] = {}

    def emit(self, event: TurnEvent) -> None:
        self.events.append(event)

    def events_for(self, day: date) -> Iterable[TurnEvent]:
        return (event for event in self.events if event.day == day.isoformat())

    def save_daily(self, subject: str, daily: DailyMetrics) -> None:
        self.days[subject, daily.day] = daily

    def read_daily(self, subject: str, start: date, end: date) -> Iterable[DailyMetrics]:
        return (
            daily
            for (owner, day), daily in self.days.items()
            if owner == subject and start.isoformat() <= day < end.isoformat()
        )


class Provider:
    def complete(self, *_: object) -> ModelResponse:
        return ModelResponse(content="Example", usage=ModelUsage(120, None))


def test_turn_metrics_to_authorized_read() -> None:
    store = Store()
    key = b"a" * 32
    principal = AuthenticatedPrincipal("synthetic-user", "test-app")
    sink = BufferedMetricsSink(store)
    orchestrator = ConversationOrchestrator(
        Provider(),
        ToolRegistry("1"),
        InMemoryConversationStore(),
        system_instruction="Example",
        metrics_recorder=MetricsRecorder(sink, subject_key=key, model_identity=MODEL),
    )
    try:
        orchestrator.execute(principal, ConversationTurn("conversation", "private prompt"))
    finally:
        sink.close()
    event = store.events[0]
    assert event.input_tokens == 120
    assert event.model_identity == MODEL
    assert event.input_complete and not event.output_complete
    assert principal.uid not in event.model_dump_json()
    assert "private prompt" not in event.model_dump_json()
    with pytest.raises(ValidationError):
        TurnEvent.model_validate({**event.model_dump(), "prompt": "private"})
    store.emit(event)
    day = date.fromisoformat(event.day)
    subject = metrics_subject(key, principal.uid)
    assert rebuild_metrics_day(store, day) == rebuild_metrics_day(store, day) == 1
    assert store.days[subject, event.day].turns == 1
    assert store.days[subject, event.day].output_complete_turns == 0

    app = create_app(
        metrics_store=store,
        metrics_operators=frozenset({"operator"}),
        metrics_subject_key=key,
    )
    app.dependency_overrides[require_authenticated_principal] = lambda: principal
    client = TestClient(app)
    end = date.fromordinal(day.toordinal() + 1)
    params = {"user_id": principal.uid, "start": event.day, "end": end.isoformat()}
    assert client.post("/v1/metrics/daily/query", json=params).status_code == 403
    app.dependency_overrides[require_authenticated_principal] = lambda: AuthenticatedPrincipal(
        "operator", "test-app"
    )
    response = client.post("/v1/metrics/daily/query", json=params)
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()[0]["input_complete_turn_tokens"] == 120
    assert response.json()[0]["usage_by_model"] == [
        {
            "provider": "openai",
            "model": "test-model",
            "calls": 1,
            "input_tokens": 120,
            "output_tokens": 0,
            "input_complete_turns": 1,
            "output_complete_turns": 0,
        }
    ]
    assert subject not in response.text
    assert principal.uid not in response.text
    wide = {
        **params,
        "start": (day - timedelta(days=730)).isoformat(),
    }
    assert client.post("/v1/metrics/daily/query", json=wide).status_code == 422
    historical = client.post("/v1/metrics/period/query", json=wide)
    assert historical.status_code == 200
    assert historical.json()["calendar_days"] == 731
    assert historical.json()["days_with_summary"] == 1
    assert historical.json()["turns"] == 1
    assert historical.json()["input_complete_turn_tokens"] == 120
    assert historical.json()["output_complete_turns"] == 0
    assert (
        client.post("/v1/metrics/daily/query", json={**params, "end": event.day}).status_code == 422
    )


def test_metrics_storage_failure_does_not_change_chat(caplog: pytest.LogCaptureFixture) -> None:
    class BrokenSink:
        def emit(self, event: TurnEvent) -> None:
            raise RuntimeError("private backend exception")

    sink = BufferedMetricsSink(BrokenSink())
    orchestrator = ConversationOrchestrator(
        Provider(),
        ToolRegistry("1"),
        InMemoryConversationStore(),
        system_instruction="Example",
        metrics_recorder=MetricsRecorder(sink, subject_key=b"a" * 32, model_identity=MODEL),
    )
    try:
        result = orchestrator.execute(
            AuthenticatedPrincipal("synthetic-user", "test"), ConversationTurn("example", "Hello")
        )
    finally:
        sink.close()
    assert result.content == "Example"
    assert "chatbot_metrics_delivery_failed" in caplog.text
    assert "private backend exception" not in caplog.text


def test_daily_usage_keeps_models_separate_and_retains_legacy_totals() -> None:
    store = Store()
    day = date(2026, 12, 15)
    subject = metrics_subject(b"a" * 32, "synthetic-user")
    for model in (MODEL, ModelIdentity(provider="openai", model="second-model"), None):
        store.emit(
            TurnEvent(
                event_id=uuid4().hex,
                subject=subject,
                day=day.isoformat(),
                outcome="completed",
                duration_ms=1,
                model_calls=1,
                model_identity=model,
                input_tokens=8,
                output_tokens=3,
                input_complete=True,
                output_complete=True,
            )
        )
    assert rebuild_metrics_day(store, day) == 1
    daily = store.days[subject, day.isoformat()]
    assert daily.input_tokens == 24
    assert [(item.model, item.input_tokens) for item in daily.usage_by_model] == [
        ("second-model", 8),
        ("test-model", 8),
    ]


@pytest.mark.skipif(
    os.environ.get("FIRESTORE_EMULATOR_HOST") != "127.0.0.1:8180",
    reason="Requires the explicitly configured local Firestore emulator",
)
def test_metrics_firestore_roundtrip() -> None:
    client = Client(project=f"demo-metrics-{uuid4().hex[:12]}", credentials=AnonymousCredentials())
    store = FirestoreMetricsStore(client, event_retention_days=7)
    key = b"a" * 32
    uid = "synthetic-user"
    orchestrator = ConversationOrchestrator(
        Provider(),
        ToolRegistry("1"),
        InMemoryConversationStore(),
        system_instruction="Example",
        metrics_recorder=MetricsRecorder(store, subject_key=key, model_identity=MODEL),
    )
    orchestrator.execute(AuthenticatedPrincipal(uid, "test"), ConversationTurn("example", "Hello"))
    today = datetime.now(UTC).date()
    end = date.fromordinal(today.toordinal() + 1)
    assert rebuild_metrics_day(store, today) == 1
    events = tuple(store.events_for(today))
    store.emit(events[0])
    assert rebuild_metrics_day(store, today) == 1
    assert next(iter(store.read_daily(metrics_subject(key, uid), today, end))).turns == 1
    subject = metrics_subject(key, uid)
    earlier = today - timedelta(days=700)
    current = next(iter(store.read_daily(subject, today, end)))
    store.save_daily(subject, current.model_copy(update={"day": earlier.isoformat()}))
    store.save_daily(metrics_subject(key, "another-user"), current)
    history = summarize_metrics_period(store.read_daily(subject, earlier, end), earlier, end)
    assert history.turns == 2
    assert history.days_with_summary == 2
    assert history.input_tokens == 240
    assert history.input_complete_turns == 2
    assert history.usage_by_model[0].calls == 2
    app = create_app(
        metrics_store=store,
        metrics_operators=frozenset({"operator"}),
        metrics_subject_key=key,
    )
    command = {"user_id": uid, "start": earlier.isoformat(), "end": end.isoformat()}
    app.dependency_overrides[require_authenticated_principal] = lambda: AuthenticatedPrincipal(
        uid, "test"
    )
    with TestClient(app) as http:
        assert http.post("/v1/metrics/period/query", json=command).status_code == 403
        app.dependency_overrides[require_authenticated_principal] = lambda: AuthenticatedPrincipal(
            "operator", "test"
        )
        response = http.post("/v1/metrics/period/query", json=command)
        assert response.status_code == 200
        assert response.json()["turns"] == 2
        assert uid not in response.text and subject not in response.text
