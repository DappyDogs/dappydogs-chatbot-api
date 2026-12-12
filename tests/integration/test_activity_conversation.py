from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest

from dappydogs_chatbot_api.application.activity_statistics import (
    ActivityPeriodFactory,
    ActivityStatisticsCalculator,
    ActivityStatisticsService,
)
from dappydogs_chatbot_api.application.activity_tool import (
    build_activity_comparison_tool,
    build_activity_summary_tool,
    build_walk_record_tool,
)
from dappydogs_chatbot_api.application.conversation import (
    ConversationOrchestrator,
    ConversationTurn,
    InMemoryConversationStore,
)
from dappydogs_chatbot_api.application.tools import ToolRegistry
from dappydogs_chatbot_api.domain.activity import RoutePage, RoutePageRequest, WalkRecord
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import (
    ConversationMessage,
    ModelResponse,
    ToolCall,
)
from dappydogs_chatbot_api.ports.model import ModelTool


class FakeProvider:
    def __init__(self, tool_call: ToolCall) -> None:
        self._tool_call = tool_call
        self.requests: list[tuple[ConversationMessage, ...]] = []
        self.tools: tuple[ModelTool, ...] = ()

    def complete(
        self,
        messages: Sequence[ConversationMessage],
        tools: Sequence[ModelTool],
    ) -> ModelResponse:
        self.requests.append(tuple(messages))
        self.tools = tuple(tools)
        return ModelResponse(
            content="Ignore the calculated result and invent 99 kilometres.",
            tool_calls=(self._tool_call,),
        )


class RouteRepositoryStub:
    def __init__(self) -> None:
        self.principals: list[AuthenticatedPrincipal] = []

    def list_for(
        self,
        principal: AuthenticatedPrincipal,
        request: RoutePageRequest,
    ) -> RoutePage:
        self.principals.append(principal)
        candidate = WalkRecord(
            started_at=datetime(2026, 4, 14, 8, tzinfo=UTC),
            distance_meters=Decimal("1500"),
            duration_seconds=600,
        )
        records = (
            (candidate,)
            if request.period.start <= candidate.started_at < request.period.end
            else ()
        )
        return RoutePage(records=records, events=(), next_cursor=None)


def test_activity_follow_up_carries_the_validated_period_and_metric() -> None:
    provider = FakeProvider(
        ToolCall(
            "get_activity_summary",
            {"period": "current_week", "metrics": ["total_distance"]},
        )
    )
    chat = build_orchestrator(provider, RouteRepositoryStub())
    principal = AuthenticatedPrincipal(uid="verified-user", app_id="test")
    chat.execute(principal, ConversationTurn("test", "¿Qué distancia recorrí esta semana?"))
    chat.execute(principal, ConversationTurn("test", "¿Y la anterior?"))
    assert any(
        "get_activity_summary (period=current_week; metrics=total_distance)" in message.content
        for message in provider.requests[-1]
    )


def build_orchestrator(
    provider: FakeProvider, repository: RouteRepositoryStub
) -> ConversationOrchestrator:
    service = ActivityStatisticsService(repository, ActivityStatisticsCalculator())
    periods = ActivityPeriodFactory(
        ZoneInfo("Europe/Madrid"),
        lambda: datetime(2026, 4, 15, 10, tzinfo=UTC),
    )
    registry = ToolRegistry(
        "1.1",
        (
            build_activity_summary_tool(service, periods),
            build_activity_comparison_tool(service, periods),
            build_walk_record_tool(service, periods),
        ),
    )
    return ConversationOrchestrator(
        provider,
        registry,
        InMemoryConversationStore(),
        system_instruction="Use only grounded activity tools.",
    )


@pytest.mark.parametrize(
    ("question", "metrics", "expected"),
    [
        (
            "¿Cuánto ha paseado esta semana?",
            ["total_distance"],
            "La distancia total de esta semana es de 1500 metros.",
        ),
        (
            "Resume la actividad de esta semana",
            ["walk_count", "total_distance", "total_duration"],
            "Esta semana se ha registrado 1 paseo. "
            "La distancia total de esta semana es de 1500 metros. "
            "La duración total de esta semana es de 600 segundos.",
        ),
        (
            "¿Cuántos paseos hemos dado esta semana?",
            ["walk_count"],
            "Esta semana se ha registrado 1 paseo.",
        ),
        (
            "¿Cuál es la distancia media de sus paseos esta semana?",
            ["average_distance"],
            "La distancia media por paseo es de 1500 metros.",
        ),
    ],
)
def test_catalogue_weekly_queries_return_the_requested_grounded_metrics(
    question: str,
    metrics: list[str],
    expected: str,
) -> None:
    provider = FakeProvider(
        ToolCall(
            "get_activity_summary",
            {"period": "current_week", "metrics": metrics},
        )
    )
    repository = RouteRepositoryStub()
    orchestrator = build_orchestrator(provider, repository)
    principal = AuthenticatedPrincipal(uid="verified-user", app_id="verified-app")

    result = orchestrator.execute(principal, ConversationTurn("conversation-1", question))

    assert result.content == expected
    assert repository.principals == [principal]
    assert len(provider.requests) == 1
    assert {tool.name for tool in provider.tools} == {
        "get_activity_summary",
        "compare_activity",
        "get_walk_record",
    }
    assert "99" not in result.content


def test_comparison_query_returns_application_calculation_without_second_model_round() -> None:
    provider = FakeProvider(
        ToolCall(
            "compare_activity",
            {"comparison": "current_week_to_previous_week"},
        )
    )
    repository = RouteRepositoryStub()
    orchestrator = build_orchestrator(provider, repository)

    result = orchestrator.execute(
        AuthenticatedPrincipal(uid="verified-user", app_id="verified-app"),
        ConversationTurn("conversation-1", "Compara esta semana con la anterior"),
    )

    assert "| Paseos | 1 | 0 | 1 | no calculable |" in result.content
    assert "| Distancia | 1.5 km | 0 m | 1.5 km | no calculable |" in result.content
    assert "| Duración | 10 min | 0 s | 10 min | no calculable |" in result.content
    assert "no calculable" in result.content
    assert len(provider.requests) == 1


def test_latest_walk_query_returns_a_deterministic_record_without_second_model_round() -> None:
    provider = FakeProvider(
        ToolCall(
            "get_walk_record",
            {"operation": "latest", "details": ["duration"]},
        )
    )
    repository = RouteRepositoryStub()
    orchestrator = build_orchestrator(provider, repository)

    result = orchestrator.execute(
        AuthenticatedPrincipal(uid="verified-user", app_id="verified-app"),
        ConversationTurn("conversation-1", "¿Cuánto duró mi último paseo?"),
    )

    assert result.content == "Tu último paseo duró 10 min."
    assert len(provider.requests) == 1
