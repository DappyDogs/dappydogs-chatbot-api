from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from enum import StrEnum
from math import isfinite


class RouteDataEventCategory(StrEnum):
    DUPLICATE_DOCUMENT = "duplicate_document"
    INVALID_DISTANCE = "invalid_distance"
    INVALID_DURATION = "invalid_duration"
    INVALID_TIMESTAMP = "invalid_timestamp"
    MALFORMED_DOCUMENT = "malformed_document"
    PRINCIPAL_MISMATCH = "principal_mismatch"
    ZERO_DISTANCE = "zero_distance"


class WalkRecordSelector(StrEnum):
    LATEST = "latest"
    LONGEST_DURATION = "longest_duration"
    SHORTEST_DURATION = "shortest_duration"
    LONGEST_DISTANCE = "longest_distance"
    SHORTEST_DISTANCE = "shortest_distance"


@dataclass(frozen=True, slots=True)
class RouteDataEvent:
    category: RouteDataEventCategory


@dataclass(frozen=True, slots=True)
class WalkRecord:
    started_at: datetime
    duration_seconds: int
    distance_meters: Decimal

    def __post_init__(self) -> None:
        if self.started_at.tzinfo is None or self.started_at.utcoffset() is None:
            raise ValueError("started_at must be timezone-aware")
        if self.started_at.utcoffset() != UTC.utcoffset(self.started_at):
            raise ValueError("started_at must use UTC")
        if self.duration_seconds <= 0:
            raise ValueError("duration_seconds must be positive")
        if self.distance_meters < 0:
            raise ValueError("distance_meters cannot be negative")


@dataclass(frozen=True, slots=True)
class RoutePeriod:
    start: datetime
    end: datetime

    def __post_init__(self) -> None:
        for value in (self.start, self.end):
            if value.tzinfo is None or value.utcoffset() is None:
                raise ValueError("Route period boundaries must be timezone-aware")
        normalized_start = self.start.astimezone(UTC)
        normalized_end = self.end.astimezone(UTC)
        if normalized_start >= normalized_end:
            raise ValueError("Route period start must precede its end")
        object.__setattr__(self, "start", normalized_start)
        object.__setattr__(self, "end", normalized_end)


@dataclass(frozen=True, slots=True)
class RouteCursor:
    time_seconds: float
    document_id: str

    def __post_init__(self) -> None:
        if not isfinite(self.time_seconds) or not 0 <= self.time_seconds <= 253_402_300_799:
            raise ValueError("Route cursor time_seconds is invalid")
        if (
            not self.document_id.strip()
            or self.document_id in {".", ".."}
            or "/" in self.document_id
            or len(self.document_id.encode("utf-8")) > 1_500
        ):
            raise ValueError("Route cursor document_id is invalid")


@dataclass(frozen=True, slots=True)
class RoutePageRequest:
    period: RoutePeriod
    page_size: int = 100
    cursor: RouteCursor | None = None

    def __post_init__(self) -> None:
        if not 1 <= self.page_size <= 500:
            raise ValueError("page_size must be between 1 and 500")
        if self.cursor is not None:
            cursor_time = datetime.fromtimestamp(self.cursor.time_seconds, tz=UTC)
            if not self.period.start <= cursor_time < self.period.end:
                raise ValueError("Route cursor must belong to the requested period")


@dataclass(frozen=True, slots=True)
class RoutePage:
    records: tuple[WalkRecord, ...]
    events: tuple[RouteDataEvent, ...]
    next_cursor: RouteCursor | None
