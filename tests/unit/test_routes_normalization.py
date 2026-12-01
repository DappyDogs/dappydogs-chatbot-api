from datetime import UTC, datetime
from decimal import Decimal

import pytest

from dappydogs_chatbot_api.domain.activity import RouteDataEventCategory
from dappydogs_chatbot_api.normalization.routes import (
    LegacyRouteFields,
    RouteNormalizationError,
    RouteNormalizer,
)


def route_fields(**overrides: object) -> LegacyRouteFields:
    fields: dict[str, object] = {
        "userId": "verified-user",
        "time": 1_767_225_600,
        "durationInSeconds": 1_800,
        "distanceInMeters": 2_500.75,
        "coordinates": "must-not-enter-domain",
        "id": "non-canonical-id",
    }
    fields.update(overrides)
    return LegacyRouteFields.from_mapping(fields)


@pytest.mark.parametrize("raw_time", [1_767_225_600, 1_767_225_600.125])
def test_normalizes_integer_and_fractional_unix_seconds(raw_time: int | float) -> None:
    result = RouteNormalizer().normalize(
        principal_uid="verified-user",
        fields=route_fields(time=raw_time),
    )

    assert result.record.started_at == datetime.fromtimestamp(raw_time, tz=UTC)
    assert result.record.duration_seconds == 1_800
    assert result.record.distance_meters == Decimal("2500.75")
    assert result.warnings == ()
    assert "must-not-enter-domain" not in repr(result)
    assert "non-canonical-id" not in repr(result)


def test_preserves_zero_distance_with_a_sanitized_warning() -> None:
    result = RouteNormalizer().normalize(
        principal_uid="verified-user",
        fields=route_fields(distanceInMeters=0),
    )

    assert result.record.distance_meters == 0
    assert result.warnings == (RouteDataEventCategory.ZERO_DISTANCE,)


@pytest.mark.parametrize(
    ("overrides", "category"),
    [
        ({"userId": "different-user"}, RouteDataEventCategory.PRINCIPAL_MISMATCH),
        ({"time": 1_767_225_600_000}, RouteDataEventCategory.INVALID_TIMESTAMP),
        ({"time": "1767225600"}, RouteDataEventCategory.INVALID_TIMESTAMP),
        ({"durationInSeconds": 0}, RouteDataEventCategory.INVALID_DURATION),
        ({"durationInSeconds": 86_401}, RouteDataEventCategory.INVALID_DURATION),
        ({"durationInSeconds": 1.5}, RouteDataEventCategory.INVALID_DURATION),
        ({"distanceInMeters": -1}, RouteDataEventCategory.INVALID_DISTANCE),
        ({"distanceInMeters": 200_001}, RouteDataEventCategory.INVALID_DISTANCE),
        ({"distanceInMeters": float("nan")}, RouteDataEventCategory.INVALID_DISTANCE),
    ],
)
def test_rejects_incompatible_values_without_defaulting_to_zero(
    overrides: dict[str, object],
    category: RouteDataEventCategory,
) -> None:
    with pytest.raises(RouteNormalizationError) as captured:
        RouteNormalizer().normalize(
            principal_uid="verified-user",
            fields=route_fields(**overrides),
        )

    assert captured.value.category is category


def test_source_contract_selects_only_required_fields() -> None:
    fields = route_fields()

    assert set(fields.values) == {
        "userId",
        "time",
        "durationInSeconds",
        "distanceInMeters",
    }
