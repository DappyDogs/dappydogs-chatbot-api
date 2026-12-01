from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from types import MappingProxyType
from typing import Final

from dappydogs_chatbot_api.domain.activity import (
    RouteDataEventCategory,
    WalkRecord,
)

ROUTE_SOURCE_FIELDS: Final = frozenset({"userId", "time", "durationInSeconds", "distanceInMeters"})
MAXIMUM_ROUTE_DURATION_SECONDS: Final = 24 * 60 * 60
MAXIMUM_ROUTE_DISTANCE_METERS: Final = Decimal("200000")


@dataclass(frozen=True, slots=True)
class LegacyRouteFields:
    values: Mapping[str, object]

    @classmethod
    def from_mapping(cls, fields: Mapping[str, object]) -> LegacyRouteFields:
        return cls(
            values=MappingProxyType(
                {name: fields[name] for name in ROUTE_SOURCE_FIELDS if name in fields}
            )
        )


@dataclass(frozen=True, slots=True)
class NormalizedRoute:
    record: WalkRecord
    warnings: tuple[RouteDataEventCategory, ...]


class RouteNormalizationError(ValueError):
    def __init__(self, category: RouteDataEventCategory) -> None:
        super().__init__(category.value)
        self.category = category


class RouteNormalizer:
    def normalize(
        self,
        *,
        principal_uid: str,
        fields: LegacyRouteFields,
    ) -> NormalizedRoute:
        if fields.values.get("userId") != principal_uid:
            raise RouteNormalizationError(RouteDataEventCategory.PRINCIPAL_MISMATCH)
        started_at = self._timestamp(fields.values.get("time"))
        duration_seconds = self._duration(fields.values.get("durationInSeconds"))
        distance_meters = self._distance(fields.values.get("distanceInMeters"))
        warnings: tuple[RouteDataEventCategory, ...] = ()
        if distance_meters == 0:
            warnings = (RouteDataEventCategory.ZERO_DISTANCE,)
        return NormalizedRoute(
            record=WalkRecord(
                started_at=started_at,
                duration_seconds=duration_seconds,
                distance_meters=distance_meters,
            ),
            warnings=warnings,
        )

    @staticmethod
    def _timestamp(value: object) -> datetime:
        number = _finite_decimal(value, RouteDataEventCategory.INVALID_TIMESTAMP)
        if number < 0 or number > Decimal("253402300799"):
            raise RouteNormalizationError(RouteDataEventCategory.INVALID_TIMESTAMP)
        try:
            return datetime.fromtimestamp(float(number), tz=UTC)
        except OverflowError, OSError, ValueError:
            raise RouteNormalizationError(RouteDataEventCategory.INVALID_TIMESTAMP) from None

    @staticmethod
    def _duration(value: object) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise RouteNormalizationError(RouteDataEventCategory.INVALID_DURATION)
        if not 1 <= value <= MAXIMUM_ROUTE_DURATION_SECONDS:
            raise RouteNormalizationError(RouteDataEventCategory.INVALID_DURATION)
        return value

    @staticmethod
    def _distance(value: object) -> Decimal:
        number = _finite_decimal(value, RouteDataEventCategory.INVALID_DISTANCE)
        if not 0 <= number <= MAXIMUM_ROUTE_DISTANCE_METERS:
            raise RouteNormalizationError(RouteDataEventCategory.INVALID_DISTANCE)
        return number


def _finite_decimal(value: object, category: RouteDataEventCategory) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, int | float | Decimal):
        raise RouteNormalizationError(category)
    try:
        number = Decimal(str(value))
    except InvalidOperation:
        raise RouteNormalizationError(category) from None
    if not number.is_finite():
        raise RouteNormalizationError(category)
    return number
