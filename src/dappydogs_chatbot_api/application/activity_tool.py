import json
from ast import literal_eval
from collections.abc import Mapping
from decimal import Decimal
from enum import StrEnum
from typing import Any

from pydantic import Field, field_validator

from dappydogs_chatbot_api.application.activity_statistics import (
    ActivityPeriodFactory,
    ActivityStatisticsService,
    ActivityStatisticsSourceError,
)
from dappydogs_chatbot_api.application.tools import (
    RegisteredTool,
    ToolArguments,
    ToolExecutionError,
    ToolResult,
)
from dappydogs_chatbot_api.domain.activity import RoutePeriod, WalkRecord, WalkRecordSelector
from dappydogs_chatbot_api.domain.activity_statistics import (
    ActivityComparison,
    ActivitySummary,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.ports.activity import RouteSourceError


class ActivityPeriod(StrEnum):
    CURRENT_WEEK = "current_week"
    PREVIOUS_WEEK = "previous_week"
    CURRENT_MONTH = "current_month"
    PREVIOUS_MONTH = "previous_month"
    PREVIOUS_YEAR = "previous_year"
    LAST_TWO_YEARS = "last_two_years"


class ActivityComparisonPeriod(StrEnum):
    CURRENT_WEEK_TO_PREVIOUS_WEEK = "current_week_to_previous_week"
    CURRENT_MONTH_TO_PREVIOUS_MONTH = "current_month_to_previous_month"


class ActivityMetric(StrEnum):
    WALK_COUNT = "walk_count"
    TOTAL_DISTANCE = "total_distance"
    TOTAL_DURATION = "total_duration"
    AVERAGE_DISTANCE = "average_distance"
    AVERAGE_DURATION = "average_duration"


class WalkDetail(StrEnum):
    STARTED_AT = "started_at"
    DURATION = "duration"
    DISTANCE = "distance"


class ActivitySummaryToolArguments(ToolArguments):
    period: ActivityPeriod = Field(
        description="Closed activity period requested by the user.",
        examples=[ActivityPeriod.CURRENT_WEEK],
    )
    metrics: tuple[ActivityMetric, ...] = Field(
        min_length=1,
        max_length=len(ActivityMetric),
        description="Exact activity metrics requested by the user.",
        examples=[[ActivityMetric.WALK_COUNT], [ActivityMetric.TOTAL_DISTANCE]],
    )

    @field_validator("metrics", mode="before")
    @classmethod
    def parse_json_encoded_metrics(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        try:
            decoded = json.loads(normalized)
        except json.JSONDecodeError:
            try:
                decoded = literal_eval(normalized)
            except SyntaxError, ValueError:
                decoded = normalized
        if isinstance(decoded, str):
            return [decoded]
        return decoded

    @field_validator("metrics")
    @classmethod
    def validate_unique_metrics(
        cls, value: tuple[ActivityMetric, ...]
    ) -> tuple[ActivityMetric, ...]:
        if len(value) != len(set(value)):
            raise ValueError("metrics must be unique")
        return value


class ActivityComparisonToolArguments(ToolArguments):
    comparison: ActivityComparisonPeriod = Field(
        description="Closed comparison requested by the user.",
        examples=[ActivityComparisonPeriod.CURRENT_MONTH_TO_PREVIOUS_MONTH],
    )


class WalkRecordToolArguments(ToolArguments):
    operation: WalkRecordSelector
    period: ActivityPeriod | None = None
    details: tuple[WalkDetail, ...] = Field(min_length=1, max_length=len(WalkDetail))

    @field_validator("details")
    @classmethod
    def validate_unique_details(cls, value: tuple[WalkDetail, ...]) -> tuple[WalkDetail, ...]:
        if len(value) != len(set(value)):
            raise ValueError("details must be unique")
        return value


class ActivitySummaryToolHandler:
    def __init__(
        self,
        service: ActivityStatisticsService,
        periods: ActivityPeriodFactory,
    ) -> None:
        self._service = service
        self._periods = periods

    def __call__(
        self,
        principal: AuthenticatedPrincipal,
        arguments: ActivitySummaryToolArguments,
    ) -> ToolResult:
        period = _activity_period(self._periods, arguments.period)
        try:
            summary = self._service.summarize(principal, period)
        except (ActivityStatisticsSourceError, RouteSourceError) as error:
            raise ToolExecutionError from error
        payload = _summary_payload(
            summary,
            period_key=arguments.period.value,
            metrics=arguments.metrics,
        )
        return ToolResult(
            payload=payload,
            final_response=_render_summary(summary, arguments.period, arguments.metrics),
        )


class ActivityComparisonToolHandler:
    def __init__(
        self,
        service: ActivityStatisticsService,
        periods: ActivityPeriodFactory,
    ) -> None:
        self._service = service
        self._periods = periods

    def __call__(
        self,
        principal: AuthenticatedPrincipal,
        arguments: ActivityComparisonToolArguments,
    ) -> ToolResult:
        if arguments.comparison is ActivityComparisonPeriod.CURRENT_WEEK_TO_PREVIOUS_WEEK:
            current = self._periods.current_week()
            baseline = self._periods.previous_week()
        else:
            current = self._periods.current_month()
            baseline = self._periods.previous_month()
        try:
            comparison = self._service.compare(principal, current, baseline)
        except (ActivityStatisticsSourceError, RouteSourceError) as error:
            raise ToolExecutionError from error
        payload = _comparison_payload(comparison, comparison_key=arguments.comparison.value)
        return ToolResult(
            payload=payload,
            final_response=_render_comparison(comparison, arguments.comparison),
        )


class WalkRecordToolHandler:
    def __init__(
        self,
        service: ActivityStatisticsService,
        periods: ActivityPeriodFactory,
    ) -> None:
        self._service = service
        self._periods = periods

    def __call__(
        self,
        principal: AuthenticatedPrincipal,
        arguments: WalkRecordToolArguments,
    ) -> ToolResult:
        period_key = "all_history" if arguments.period is None else arguments.period.value
        period = (
            self._periods.all_history()
            if arguments.period is None
            else _activity_period(self._periods, arguments.period)
        )
        try:
            record = self._service.select_walk(principal, period, arguments.operation)
        except (ActivityStatisticsSourceError, RouteSourceError) as error:
            raise ToolExecutionError from error
        payload: Mapping[str, Any] = {
            "status": "no_activity" if record is None else "activity_found",
            "operation": arguments.operation.value,
            "period": {"key": period_key, **_period_payload(period)},
            "walk": None if record is None else _walk_payload(record, arguments.details),
        }
        return ToolResult(
            payload=payload,
            final_response=_render_walk_record(
                record, arguments.operation, arguments.period, arguments.details
            ),
        )


def build_activity_summary_tool(
    service: ActivityStatisticsService,
    periods: ActivityPeriodFactory,
) -> RegisteredTool[ActivitySummaryToolArguments]:
    return RegisteredTool(
        name="get_activity_summary",
        description=(
            "Return the authenticated user's deterministic walk count, total distance, "
            "total duration, and per-walk averages for the current or previous week, or "
            "the current or previous month, previous calendar year, or last two years. "
            "Request only the exact metrics needed and use one closed period value."
        ),
        arguments_type=ActivitySummaryToolArguments,
        handler=ActivitySummaryToolHandler(service, periods),
    )


def build_activity_comparison_tool(
    service: ActivityStatisticsService,
    periods: ActivityPeriodFactory,
) -> RegisteredTool[ActivityComparisonToolArguments]:
    return RegisteredTool(
        name="compare_activity",
        description=(
            "Compare the authenticated user's current week with the previous complete week, "
            "or the current month with the previous complete month. Return only deterministic "
            "differences and percentages calculated by the application."
        ),
        arguments_type=ActivityComparisonToolArguments,
        handler=ActivityComparisonToolHandler(service, periods),
    )


def build_walk_record_tool(
    service: ActivityStatisticsService,
    periods: ActivityPeriodFactory,
) -> RegisteredTool[WalkRecordToolArguments]:
    return RegisteredTool(
        name="get_walk_record",
        description=(
            "Return the authenticated user's latest, longest, or shortest valid walk. "
            "Use distance or duration only after the user has specified the criterion. "
            "Use period only when the user explicitly asks for the current or previous "
            "week, month or year range; omit it for the complete history. Request only the details "
            "needed. Zero-distance records are excluded from individual walk queries."
        ),
        arguments_type=WalkRecordToolArguments,
        handler=WalkRecordToolHandler(service, periods),
    )


def _activity_period(periods: ActivityPeriodFactory, period: ActivityPeriod) -> RoutePeriod:
    return {
        ActivityPeriod.CURRENT_WEEK: periods.current_week,
        ActivityPeriod.PREVIOUS_WEEK: periods.previous_week,
        ActivityPeriod.CURRENT_MONTH: periods.current_month,
        ActivityPeriod.PREVIOUS_MONTH: periods.previous_month,
        ActivityPeriod.PREVIOUS_YEAR: periods.previous_year,
        ActivityPeriod.LAST_TWO_YEARS: periods.last_two_years,
    }[period]()


def _period_payload(period: RoutePeriod) -> Mapping[str, str]:
    return {
        "start_inclusive_utc": period.start.isoformat(),
        "end_exclusive_utc": period.end.isoformat(),
    }


def _summary_payload(
    summary: ActivitySummary,
    *,
    period_key: str,
    metrics: tuple[ActivityMetric, ...] | None = None,
) -> Mapping[str, Any]:
    values: dict[ActivityMetric, tuple[str, int | str | None]] = {
        ActivityMetric.WALK_COUNT: ("walk_count", summary.walk_count),
        ActivityMetric.TOTAL_DISTANCE: (
            "total_distance_meters",
            _decimal_text(summary.total_distance_meters),
        ),
        ActivityMetric.TOTAL_DURATION: (
            "total_duration_seconds",
            summary.total_duration_seconds,
        ),
        ActivityMetric.AVERAGE_DISTANCE: (
            "average_distance_meters",
            _optional_decimal_text(summary.average_distance_meters),
        ),
        ActivityMetric.AVERAGE_DURATION: (
            "average_duration_seconds",
            _optional_decimal_text(summary.average_duration_seconds),
        ),
    }
    selected = tuple(ActivityMetric) if metrics is None else metrics
    return {
        "status": "no_activity" if summary.is_empty else "activity_found",
        "period": {"key": period_key, **_period_payload(summary.period)},
        "metrics": {values[metric][0]: values[metric][1] for metric in selected},
    }


def _comparison_payload(
    comparison: ActivityComparison,
    *,
    comparison_key: str,
) -> Mapping[str, Any]:
    return {
        "status": "comparison_available",
        "comparison": comparison_key,
        "current": _summary_payload(comparison.current, period_key="current"),
        "baseline": _summary_payload(comparison.baseline, period_key="baseline"),
        "differences": {
            "walk_count": comparison.walk_count_difference,
            "distance_meters": _decimal_text(comparison.distance_difference_meters),
            "duration_seconds": comparison.duration_difference_seconds,
        },
        "change_percent": {
            "walk_count": _optional_decimal_text(comparison.walk_count_change_percent),
            "distance": _optional_decimal_text(comparison.distance_change_percent),
            "duration": _optional_decimal_text(comparison.duration_change_percent),
        },
    }


def _walk_payload(record: WalkRecord, details: tuple[WalkDetail, ...]) -> Mapping[str, str | int]:
    values: dict[WalkDetail, tuple[str, str | int]] = {
        WalkDetail.STARTED_AT: ("started_at_utc", record.started_at.isoformat()),
        WalkDetail.DURATION: ("duration_seconds", record.duration_seconds),
        WalkDetail.DISTANCE: ("distance_meters", _decimal_text(record.distance_meters)),
    }
    return {values[detail][0]: values[detail][1] for detail in details}


def _render_summary(
    summary: ActivitySummary,
    period: ActivityPeriod,
    metrics: tuple[ActivityMetric, ...],
) -> str:
    period_label = {
        ActivityPeriod.CURRENT_WEEK: "esta semana",
        ActivityPeriod.PREVIOUS_WEEK: "la semana pasada",
        ActivityPeriod.CURRENT_MONTH: "este mes",
        ActivityPeriod.PREVIOUS_MONTH: "el mes pasado",
        ActivityPeriod.PREVIOUS_YEAR: "el año pasado",
        ActivityPeriod.LAST_TWO_YEARS: "en los últimos dos años",
    }[period]
    period_of_label = {
        ActivityPeriod.PREVIOUS_MONTH: "del mes pasado",
        ActivityPeriod.PREVIOUS_YEAR: "del año pasado",
        ActivityPeriod.LAST_TWO_YEARS: "de los últimos dos años",
    }.get(period, f"de {period_label}")
    if summary.is_empty:
        return f"No hay paseos registrados {period_label}."
    renderers = {
        ActivityMetric.WALK_COUNT: lambda: (
            f"{period_label.capitalize()} se "
            f"{'ha' if summary.walk_count == 1 else 'han'} registrado "
            f"{_walk_count_text(summary.walk_count)}."
        ),
        ActivityMetric.TOTAL_DISTANCE: lambda: (
            f"La distancia total {period_of_label} es de "
            f"{_display_decimal(summary.total_distance_meters)} metros."
        ),
        ActivityMetric.TOTAL_DURATION: lambda: (
            f"La duración total {period_of_label} es de {summary.total_duration_seconds} segundos."
        ),
        ActivityMetric.AVERAGE_DISTANCE: lambda: (
            "La distancia media por paseo es de "
            f"{_display_decimal_required(summary.average_distance_meters)} metros."
        ),
        ActivityMetric.AVERAGE_DURATION: lambda: (
            "La duración media por paseo es de "
            f"{_display_decimal_required(summary.average_duration_seconds)} segundos."
        ),
    }
    return " ".join(renderers[metric]() for metric in metrics)


def _render_comparison(
    comparison: ActivityComparison,
    period: ActivityComparisonPeriod,
) -> str:
    if period is ActivityComparisonPeriod.CURRENT_WEEK_TO_PREVIOUS_WEEK:
        current_label = "Esta semana"
        baseline_label = "Semana anterior"
    else:
        current_label = "Este mes"
        baseline_label = "Mes anterior"
    return "\n".join(
        (
            "### Comparación de actividad",
            "",
            f"| Métrica | {current_label} | {baseline_label} | Diferencia | Variación |",
            "|---|---:|---:|---:|---:|",
            f"| Paseos | {comparison.current.walk_count} | "
            f"{comparison.baseline.walk_count} | {comparison.walk_count_difference} | "
            f"{_percentage_text(comparison.walk_count_change_percent)} |",
            f"| Distancia | {_distance_text(comparison.current.total_distance_meters)} | "
            f"{_distance_text(comparison.baseline.total_distance_meters)} | "
            f"{_distance_text(comparison.distance_difference_meters)} | "
            f"{_percentage_text(comparison.distance_change_percent)} |",
            f"| Duración | {_duration_text(comparison.current.total_duration_seconds)} | "
            f"{_duration_text(comparison.baseline.total_duration_seconds)} | "
            f"{_duration_text(comparison.duration_difference_seconds)} | "
            f"{_percentage_text(comparison.duration_change_percent)} |",
        )
    )


def _render_walk_record(
    record: WalkRecord | None,
    operation: WalkRecordSelector,
    period: ActivityPeriod | None,
    details: tuple[WalkDetail, ...],
) -> str:
    if record is None:
        return "No hay paseos válidos registrados para esa consulta."
    subject = {
        WalkRecordSelector.LATEST: "Tu último paseo",
        WalkRecordSelector.LONGEST_DURATION: "Tu paseo de mayor duración",
        WalkRecordSelector.SHORTEST_DURATION: "Tu paseo de menor duración",
        WalkRecordSelector.LONGEST_DISTANCE: "Tu paseo de mayor distancia",
        WalkRecordSelector.SHORTEST_DISTANCE: "Tu paseo de menor distancia",
    }[operation]
    if period is not None:
        subject += (
            " "
            + {
                ActivityPeriod.CURRENT_WEEK: "de esta semana",
                ActivityPeriod.PREVIOUS_WEEK: "de la semana pasada",
                ActivityPeriod.CURRENT_MONTH: "de este mes",
                ActivityPeriod.PREVIOUS_MONTH: "del mes pasado",
                ActivityPeriod.PREVIOUS_YEAR: "del año pasado",
                ActivityPeriod.LAST_TWO_YEARS: "de los últimos dos años",
            }[period]
        )
    facts = {
        WalkDetail.STARTED_AT: lambda: f"comenzó el {record.started_at:%d/%m/%Y a las %H:%M} UTC",
        WalkDetail.DURATION: lambda: f"duró {_duration_text(record.duration_seconds)}",
        WalkDetail.DISTANCE: lambda: (
            f"tuvo una distancia de {_distance_text(record.distance_meters)}"
        ),
    }
    rendered = [facts[detail]() for detail in details]
    return f"{subject} " + _join_facts(rendered) + "."


def _join_facts(facts: list[str]) -> str:
    if len(facts) == 1:
        return facts[0]
    return ", ".join(facts[:-1]) + " y " + facts[-1]


def _decimal_text(value: Decimal) -> str:
    return format(value, "f")


def _display_decimal(value: Decimal) -> str:
    rounded = value.quantize(Decimal("0.01"))
    return format(rounded, "f").rstrip("0").rstrip(".") or "0"


def _distance_text(value: Decimal) -> str:
    if abs(value) >= 1_000:
        return f"{_display_decimal(value / Decimal(1_000))} km"
    return f"{_display_decimal(value)} m"


def _duration_text(value: int) -> str:
    sign = "-" if value < 0 else ""
    remaining = abs(value)
    hours, remaining = divmod(remaining, 3_600)
    minutes, seconds = divmod(remaining, 60)
    parts = []
    if hours:
        parts.append(f"{hours} h")
    if minutes:
        parts.append(f"{minutes} min")
    if seconds or not parts:
        parts.append(f"{seconds} s")
    return sign + " ".join(parts)


def _optional_decimal_text(value: Decimal | None) -> str | None:
    return None if value is None else _decimal_text(value)


def _decimal_text_required(value: Decimal | None) -> str:
    if value is None:
        raise ToolExecutionError
    return _decimal_text(value)


def _display_decimal_required(value: Decimal | None) -> str:
    if value is None:
        raise ToolExecutionError
    return _display_decimal(value)


def _percentage_text(value: Decimal | None) -> str:
    if value is None:
        return "no calculable"
    return f"{_display_decimal(value)} %"


def _walk_count_text(value: int) -> str:
    unit = "paseo" if abs(value) == 1 else "paseos"
    return f"{value} {unit}"
