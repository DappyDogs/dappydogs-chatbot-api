from dataclasses import dataclass
from decimal import Decimal

from dappydogs_chatbot_api.domain.activity import RoutePeriod


@dataclass(frozen=True, slots=True)
class ActivitySummary:
    period: RoutePeriod
    walk_count: int
    total_distance_meters: Decimal
    total_duration_seconds: int
    average_distance_meters: Decimal | None
    average_duration_seconds: Decimal | None

    def __post_init__(self) -> None:
        if self.walk_count < 0:
            raise ValueError("walk_count cannot be negative")
        if not self.total_distance_meters.is_finite() or self.total_distance_meters < 0:
            raise ValueError("total_distance_meters must be finite and non-negative")
        if self.total_duration_seconds < 0:
            raise ValueError("total_duration_seconds cannot be negative")
        averages = (self.average_distance_meters, self.average_duration_seconds)
        if any(value is not None and (not value.is_finite() or value < 0) for value in averages):
            raise ValueError("Activity averages must be finite and non-negative")
        if self.walk_count == 0:
            if self.total_distance_meters != 0 or self.total_duration_seconds != 0:
                raise ValueError("An empty summary cannot contain activity totals")
            if any(value is not None for value in averages):
                raise ValueError("An empty summary cannot contain averages")
        elif any(value is None for value in averages):
            raise ValueError("A non-empty summary must contain averages")

    @property
    def is_empty(self) -> bool:
        return self.walk_count == 0


@dataclass(frozen=True, slots=True)
class ActivityComparison:
    current: ActivitySummary
    baseline: ActivitySummary
    walk_count_difference: int
    distance_difference_meters: Decimal
    duration_difference_seconds: int
    walk_count_change_percent: Decimal | None
    distance_change_percent: Decimal | None
    duration_change_percent: Decimal | None
