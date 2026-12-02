from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime

import pytest
from google.cloud.firestore_v1.base_query import FieldFilter

from dappydogs_chatbot_api.adapters.routes import (
    ROUTE_PROJECTION,
    FirestoreRouteRepository,
)
from dappydogs_chatbot_api.domain.activity import (
    RouteCursor,
    RouteDataEventCategory,
    RoutePageRequest,
    RoutePeriod,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.normalization.routes import RouteNormalizer
from dappydogs_chatbot_api.ports.activity import RouteSourceError


@dataclass
class FakeSnapshot:
    id: str
    fields: Mapping[str, object] | None
    materializations: int = 0

    def to_dict(self) -> Mapping[str, object] | None:
        self.materializations += 1
        return self.fields


@dataclass(frozen=True)
class FakeDocumentReference:
    id: str


class RecordingQuery:
    def __init__(self, snapshots: Iterable[FakeSnapshot]) -> None:
        self.snapshots = tuple(snapshots)
        self.filters: list[FieldFilter] = []
        self.orderings: list[str] = []
        self.projection: tuple[str, ...] | None = None
        self.limit_count: int | None = None
        self.cursor: Mapping[str, object] | None = None
        self.timeout: float | None = None

    def where(self, *, filter: FieldFilter) -> RecordingQuery:
        self.filters.append(filter)
        return self

    def order_by(self, field_path: str) -> RecordingQuery:
        self.orderings.append(field_path)
        return self

    def select(self, field_paths: tuple[str, ...]) -> RecordingQuery:
        self.projection = field_paths
        return self

    def limit(self, count: int) -> RecordingQuery:
        self.limit_count = count
        return self

    def start_after(self, document_fields: Mapping[str, object]) -> RecordingQuery:
        self.cursor = document_fields
        return self

    def stream(
        self,
        *,
        timeout: float,
        retry: object | None,
    ) -> Iterable[FakeSnapshot]:
        self.timeout = timeout
        assert retry is None
        if self.limit_count is None:
            return self.snapshots
        return self.snapshots[: self.limit_count]


class RecordingCollection(RecordingQuery):
    def document(self, document_id: str) -> FakeDocumentReference:
        return FakeDocumentReference(document_id)


class RecordingClient:
    def __init__(self, snapshots: Iterable[FakeSnapshot]) -> None:
        self.query = RecordingCollection(snapshots)
        self.collections: list[str] = []

    def collection(self, collection_name: str) -> RecordingCollection:
        self.collections.append(collection_name)
        return self.query


def principal() -> AuthenticatedPrincipal:
    return AuthenticatedPrincipal(uid="verified-user", app_id="verified-app")


def period() -> RoutePeriod:
    return RoutePeriod(
        start=datetime(2026, 1, 1, tzinfo=UTC),
        end=datetime(2026, 2, 1, tzinfo=UTC),
    )


def fields(**overrides: object) -> dict[str, object]:
    result: dict[str, object] = {
        "userId": "verified-user",
        "time": datetime(2026, 1, 2, tzinfo=UTC).timestamp(),
        "durationInSeconds": 1_200,
        "distanceInMeters": 1_500.5,
    }
    result.update(overrides)
    return result


def test_query_is_scoped_projected_ordered_and_bounded() -> None:
    client = RecordingClient([FakeSnapshot("route-1", fields())])
    repository = FirestoreRouteRepository(client, RouteNormalizer())

    result = repository.list_for(principal(), RoutePageRequest(period(), page_size=25))

    assert len(result.records) == 1
    assert client.collections == ["Routes"]
    assert [(item.field_path, item.op_string, item.value) for item in client.query.filters] == [
        ("userId", "==", "verified-user"),
        ("time", ">=", period().start.timestamp()),
        ("time", "<", period().end.timestamp()),
    ]
    assert client.query.orderings == ["time", "__name__"]
    assert client.query.projection == ROUTE_PROJECTION
    assert "coordinates" not in client.query.projection
    assert client.query.limit_count == 26
    assert client.query.timeout == 10.0


def test_pagination_uses_a_stable_time_and_document_cursor() -> None:
    first = FakeSnapshot("route-1", fields())
    second_time = datetime(2026, 1, 3, tzinfo=UTC).timestamp()
    second = FakeSnapshot("route-2", fields(time=second_time))
    client = RecordingClient([first, second])
    repository = FirestoreRouteRepository(client, RouteNormalizer())

    page = repository.list_for(principal(), RoutePageRequest(period(), page_size=1))

    assert len(page.records) == 1
    assert page.next_cursor == RouteCursor(first.fields["time"], "route-1")  # type: ignore[arg-type]
    assert first.materializations == 1

    next_client = RecordingClient([])
    next_repository = FirestoreRouteRepository(next_client, RouteNormalizer())
    next_repository.list_for(
        principal(),
        RoutePageRequest(period(), page_size=1, cursor=page.next_cursor),
    )

    assert next_client.query.cursor == {
        "time": first.fields["time"],  # type: ignore[index]
        "__name__": FakeDocumentReference("route-1"),
    }


def test_invalid_duplicate_and_zero_distance_documents_emit_sanitized_events() -> None:
    client = RecordingClient(
        [
            FakeSnapshot("route-1", fields(distanceInMeters=0)),
            FakeSnapshot("route-1", fields()),
            FakeSnapshot("route-2", fields(durationInSeconds=0)),
            FakeSnapshot("route-3", fields(userId="different-user")),
            FakeSnapshot("route-4", None),
        ]
    )
    repository = FirestoreRouteRepository(client, RouteNormalizer())

    page = repository.list_for(principal(), RoutePageRequest(period(), page_size=10))

    assert len(page.records) == 1
    assert [event.category for event in page.events] == [
        RouteDataEventCategory.ZERO_DISTANCE,
        RouteDataEventCategory.DUPLICATE_DOCUMENT,
        RouteDataEventCategory.INVALID_DURATION,
        RouteDataEventCategory.PRINCIPAL_MISMATCH,
        RouteDataEventCategory.MALFORMED_DOCUMENT,
    ]
    assert all(not hasattr(event, "document_id") for event in page.events)


def test_provider_failure_is_wrapped_without_exposing_details() -> None:
    class FailingClient:
        def collection(self, _collection_name: str) -> RecordingCollection:
            raise RuntimeError("sensitive provider detail")

    repository = FirestoreRouteRepository(FailingClient(), RouteNormalizer())

    with pytest.raises(RouteSourceError, match="Route source is unavailable") as captured:
        repository.list_for(principal(), RoutePageRequest(period()))

    assert "sensitive provider detail" not in str(captured.value)


@pytest.mark.parametrize("timeout_seconds", [0, -1, float("nan"), float("inf")])
def test_repository_rejects_invalid_timeouts(timeout_seconds: float) -> None:
    with pytest.raises(ValueError, match="timeout_seconds"):
        FirestoreRouteRepository(
            RecordingClient([]),
            RouteNormalizer(),
            timeout_seconds=timeout_seconds,
        )


@pytest.mark.parametrize("page_size", [0, 501])
def test_page_size_is_bounded(page_size: int) -> None:
    with pytest.raises(ValueError, match="page_size"):
        RoutePageRequest(period(), page_size=page_size)


def test_period_requires_ordered_timezone_aware_boundaries() -> None:
    with pytest.raises(ValueError, match="timezone-aware"):
        RoutePeriod(datetime(2026, 1, 1), datetime(2026, 1, 2))
    with pytest.raises(ValueError, match="precede"):
        RoutePeriod(period().end, period().start)


@pytest.mark.parametrize(
    "cursor",
    [
        RouteCursor(datetime(2025, 12, 31, tzinfo=UTC).timestamp(), "route-1"),
        RouteCursor(datetime(2026, 2, 1, tzinfo=UTC).timestamp(), "route-1"),
    ],
)
def test_cursor_must_belong_to_the_requested_period(cursor: RouteCursor) -> None:
    with pytest.raises(ValueError, match="requested period"):
        RoutePageRequest(period(), cursor=cursor)


@pytest.mark.parametrize(
    ("time_seconds", "document_id"),
    [
        (float("nan"), "route-1"),
        (float("inf"), "route-1"),
        (-1, "route-1"),
        (253_402_300_800, "route-1"),
        (1, ""),
        (1, "../route-1"),
        (1, "."),
    ],
)
def test_cursor_rejects_malformed_untrusted_values(time_seconds: float, document_id: str) -> None:
    with pytest.raises(ValueError, match="Route cursor"):
        RouteCursor(time_seconds, document_id)
