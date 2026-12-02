import json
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
from dappydogs_chatbot_api.application.tools import (
    InvalidToolArgumentsError,
    ToolRegistry,
)
from dappydogs_chatbot_api.domain.activity import RoutePage, RoutePageRequest, WalkRecord
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import ToolCall


class RouteRepositoryStub:
    def __init__(self, records: tuple[WalkRecord, ...]) -> None:
        self.records = records
        self.requests: list[tuple[AuthenticatedPrincipal, RoutePageRequest]] = []

    def list_for(
        self,
        principal: AuthenticatedPrincipal,
        request: RoutePageRequest,
    ) -> RoutePage:
        self.requests.append((principal, request))
        records = tuple(
            record
            for record in self.records
            if request.period.start <= record.started_at < request.period.end
        )
        return RoutePage(records=records, events=(), next_cursor=None)


def principal() -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(uid="verified-user", app_id="verified-app")


def periods() -> ActivityPeriodFactory:
    return ActivityPeriodFactory(
        ZoneInfo("Europe/Madrid"),
        lambda: datetime(2026, 4, 15, 10, tzinfo=UTC),
    )


def walk(day: int, distance: str, duration: int) -> WalkRecord:
    return WalkRecord(
        started_at=datetime(2026, 4, day, 8, tzinfo=UTC),
        distance_meters=Decimal(distance),
        duration_seconds=duration,
    )


def registry(repository: RouteRepositoryStub) -> ToolRegistry:
    service = ActivityStatisticsService(repository, ActivityStatisticsCalculator())
    return ToolRegistry(
        "1.1",
        (
            build_activity_summary_tool(service, periods()),
            build_activity_comparison_tool(service, periods()),
            build_walk_record_tool(service, periods()),
        ),
    )


def test_summary_tool_returns_minimized_grounded_metrics_and_period_evidence() -> None:
    repository = RouteRepositoryStub((walk(13, "1200.5", 600), walk(14, "799.5", 300)))
    tools = registry(repository)

    result = tools.execute(
        principal(),
        tools.prepare(
            ToolCall(
                "get_activity_summary",
                {
                    "period": "current_week",
                    "metrics": [
                        "walk_count",
                        "total_distance",
                        "total_duration",
                        "average_distance",
                        "average_duration",
                    ],
                },
            )
        ),
    )

    payload = json.loads(result.content)
    assert payload["status"] == "activity_found"
    assert payload["metrics"] == {
        "average_distance_meters": "1000.0",
        "average_duration_seconds": "450",
        "total_distance_meters": "2000.0",
        "total_duration_seconds": 900,
        "walk_count": 2,
    }
    assert payload["period"]["key"] == "current_week"
    assert result.final_response == (
        "Esta semana se han registrado 2 paseos. "
        "La distancia total de esta semana es de 2000 metros. "
        "La duración total de esta semana es de 900 segundos. "
        "La distancia media por paseo es de 1000 metros. "
        "La duración media por paseo es de 450 segundos."
    )
    assert repository.requests[0][0] == principal()


def test_summary_tool_distinguishes_an_empty_period_from_a_source_failure() -> None:
    tools = registry(RouteRepositoryStub(()))

    result = tools.execute(
        principal(),
        tools.prepare(
            ToolCall(
                "get_activity_summary",
                {"period": "current_month", "metrics": ["walk_count"]},
            )
        ),
    )

    assert json.loads(result.content)["status"] == "no_activity"
    assert result.final_response == "No hay paseos registrados este mes."


def test_summary_tool_supports_previous_month() -> None:
    repository = RouteRepositoryStub(
        (
            WalkRecord(
                started_at=datetime(2026, 3, 7, 8, tzinfo=UTC),
                distance_meters=Decimal("1000"),
                duration_seconds=600,
            ),
        )
    )
    tools = registry(repository)

    result = tools.execute(
        principal(),
        tools.prepare(
            ToolCall(
                "get_activity_summary",
                {"period": "previous_month", "metrics": ["walk_count"]},
            )
        ),
    )

    assert result.final_response == "El mes pasado se ha registrado 1 paseo."


def test_comparison_tool_uses_only_closed_periods_and_calculated_values() -> None:
    repository = RouteRepositoryStub(
        (
            walk(7, "1000", 600),
            walk(13, "1000", 600),
            walk(14, "2000", 900),
        )
    )
    tools = registry(repository)

    result = tools.execute(
        principal(),
        tools.prepare(
            ToolCall(
                "compare_activity",
                {"comparison": "current_week_to_previous_week"},
            )
        ),
    )

    payload = json.loads(result.content)
    assert payload["current"]["metrics"]["walk_count"] == 2
    assert payload["baseline"]["metrics"]["walk_count"] == 1
    assert payload["differences"] == {
        "distance_meters": "2000",
        "duration_seconds": 900,
        "walk_count": 1,
    }
    assert payload["change_percent"]["walk_count"] == "100"
    assert result.final_response == (
        "### Comparación de actividad\n\n"
        "| Métrica | Esta semana | Semana anterior | Diferencia | Variación |\n"
        "|---|---:|---:|---:|---:|\n"
        "| Paseos | 2 | 1 | 1 | 100 % |\n"
        "| Distancia | 3 km | 1 km | 2 km | 200 % |\n"
        "| Duración | 25 min | 10 min | 15 min | 150 % |"
    )
    assert len(repository.requests) == 2


@pytest.mark.parametrize(
    ("name", "arguments"),
    [
        ("get_activity_summary", {"period": "yesterday", "metrics": ["walk_count"]}),
        (
            "get_activity_summary",
            {"period": "current_week", "metrics": ["walk_count"], "uid": "other-user"},
        ),
        ("get_activity_summary", {"period": "current_week", "metrics": []}),
        (
            "get_activity_summary",
            {"period": "current_week", "metrics": ["walk_count", "walk_count"]},
        ),
        (
            "compare_activity",
            {"comparison": "custom", "start": "2026-01-01", "end": "2026-02-01"},
        ),
    ],
)
def test_activity_tools_reject_unapproved_periods_identity_and_custom_boundaries(
    name: str,
    arguments: dict[str, str],
) -> None:
    repository = RouteRepositoryStub(())
    tools = registry(repository)

    with pytest.raises(InvalidToolArgumentsError):
        tools.prepare(ToolCall(name, arguments))

    assert repository.requests == []


def test_model_contract_never_exposes_identity_or_raw_route_fields() -> None:
    contracts = registry(RouteRepositoryStub(())).model_contracts()
    serialized = json.dumps([contract.parameters for contract in contracts])

    assert "uid" not in serialized
    assert "userId" not in serialized
    assert "coordinates" not in serialized
    assert '"start":' not in serialized
    assert '"end":' not in serialized


@pytest.mark.parametrize(
    ("operation", "expected_distance", "expected_duration"),
    [
        ("latest", "800", 300),
        ("longest_duration", "1200", 600),
        ("shortest_duration", "800", 300),
        ("longest_distance", "1200", 600),
        ("shortest_distance", "800", 300),
    ],
)
def test_walk_record_tool_selects_deterministic_history_extremes(
    operation: str, expected_distance: str, expected_duration: int
) -> None:
    repository = RouteRepositoryStub(
        (
            walk(12, "0", 120),
            walk(13, "1200", 600),
            walk(14, "800", 300),
        )
    )
    tools = registry(repository)

    result = tools.execute(
        principal(),
        tools.prepare(
            ToolCall(
                "get_walk_record",
                {
                    "operation": operation,
                    "details": ["duration", "distance"],
                },
            )
        ),
    )

    payload = json.loads(result.content)
    assert payload["period"]["key"] == "all_history"
    assert payload["walk"] == {
        "distance_meters": expected_distance,
        "duration_seconds": expected_duration,
    }


def test_walk_record_tool_limits_selection_to_an_explicit_period() -> None:
    repository = RouteRepositoryStub(
        (
            WalkRecord(
                started_at=datetime(2026, 3, 31, 8, tzinfo=UTC),
                distance_meters=Decimal("5000"),
                duration_seconds=1800,
            ),
            walk(14, "800", 300),
        )
    )
    tools = registry(repository)

    result = tools.execute(
        principal(),
        tools.prepare(
            ToolCall(
                "get_walk_record",
                {
                    "operation": "longest_distance",
                    "period": "current_month",
                    "details": ["distance"],
                },
            )
        ),
    )

    assert json.loads(result.content)["walk"] == {"distance_meters": "800"}
    assert (
        result.final_response
        == "Tu paseo de mayor distancia de este mes tuvo una distancia de 800 m."
    )


def test_walk_record_tool_reports_no_valid_distance_record() -> None:
    tools = registry(RouteRepositoryStub((walk(14, "0", 300),)))

    result = tools.execute(
        principal(),
        tools.prepare(
            ToolCall(
                "get_walk_record",
                {"operation": "shortest_distance", "details": ["distance"]},
            )
        ),
    )

    assert json.loads(result.content)["status"] == "no_activity"
    assert result.final_response == "No hay paseos válidos registrados para esa consulta."
