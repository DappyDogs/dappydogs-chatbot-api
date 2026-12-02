import logging
from collections.abc import Iterable, Mapping
from math import isfinite
from typing import Protocol

from google.cloud.firestore_v1.base_query import FieldFilter

from dappydogs_chatbot_api.domain.activity import (
    RouteCursor,
    RouteDataEvent,
    RouteDataEventCategory,
    RoutePage,
    RoutePageRequest,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.normalization.routes import (
    LegacyRouteFields,
    RouteNormalizationError,
    RouteNormalizer,
)
from dappydogs_chatbot_api.ports.activity import RouteSourceError

ROUTE_PROJECTION = ("userId", "time", "durationInSeconds", "distanceInMeters")
_logger = logging.getLogger("dappydogs_chatbot_api.route_compatibility")


class FirestoreRouteSnapshot(Protocol):
    @property
    def id(self) -> str: ...

    def to_dict(self) -> Mapping[str, object] | None: ...


class FirestoreRouteQuery(Protocol):
    def where(self, *, filter: FieldFilter) -> FirestoreRouteQuery: ...

    def order_by(self, field_path: str) -> FirestoreRouteQuery: ...

    def select(self, field_paths: tuple[str, ...]) -> FirestoreRouteQuery: ...

    def limit(self, count: int) -> FirestoreRouteQuery: ...

    def start_after(self, document_fields: Mapping[str, object]) -> FirestoreRouteQuery: ...

    def stream(
        self,
        *,
        timeout: float,
        retry: object | None,
    ) -> Iterable[FirestoreRouteSnapshot]: ...


class FirestoreRouteDocumentReference(Protocol):
    pass


class FirestoreRouteCollection(FirestoreRouteQuery, Protocol):
    def document(self, document_id: str) -> FirestoreRouteDocumentReference: ...


class FirestoreRouteClient(Protocol):
    def collection(self, collection_name: str) -> FirestoreRouteCollection: ...


class FirestoreRouteRepository:
    def __init__(
        self,
        client: FirestoreRouteClient,
        normalizer: RouteNormalizer,
        *,
        timeout_seconds: float = 10.0,
    ) -> None:
        if not isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
        self._client = client
        self._normalizer = normalizer
        self._timeout_seconds = timeout_seconds

    def list_for(
        self,
        principal: AuthenticatedPrincipal,
        request: RoutePageRequest,
    ) -> RoutePage:
        try:
            collection = self._client.collection("Routes")
            query = self._build_query(collection, principal, request)
            snapshots = tuple(query.stream(timeout=self._timeout_seconds, retry=None))
        except Exception as error:
            raise RouteSourceError("Route source is unavailable") from error
        page = self._normalize_page(principal, request, snapshots)
        for event in page.events:
            _logger.info("route_compatibility_event", extra={"category": event.category})
        return page

    @staticmethod
    def _build_query(
        collection: FirestoreRouteCollection,
        principal: AuthenticatedPrincipal,
        request: RoutePageRequest,
    ) -> FirestoreRouteQuery:
        query = collection.where(filter=FieldFilter("userId", "==", principal.uid))
        query = query.where(filter=FieldFilter("time", ">=", request.period.start.timestamp()))
        query = query.where(filter=FieldFilter("time", "<", request.period.end.timestamp()))
        query = query.order_by("time").order_by("__name__")
        query = query.select(ROUTE_PROJECTION).limit(request.page_size + 1)
        if request.cursor is not None:
            query = query.start_after(
                {
                    "time": request.cursor.time_seconds,
                    "__name__": collection.document(request.cursor.document_id),
                }
            )
        return query

    def _normalize_page(
        self,
        principal: AuthenticatedPrincipal,
        request: RoutePageRequest,
        snapshots: tuple[FirestoreRouteSnapshot, ...],
    ) -> RoutePage:
        records = []
        events = []
        seen_document_ids: set[str] = set()
        last_consumed: FirestoreRouteSnapshot | None = None
        last_consumed_time: float | None = None
        has_more = len(snapshots) > request.page_size
        for snapshot in snapshots[: request.page_size]:
            last_consumed = snapshot
            last_consumed_time = None
            is_duplicate = snapshot.id in seen_document_ids
            seen_document_ids.add(snapshot.id)
            try:
                fields = snapshot.to_dict()
            except Exception as error:
                raise RouteSourceError("Route source is unavailable") from error
            if fields is None:
                events.append(RouteDataEvent(RouteDataEventCategory.MALFORMED_DOCUMENT))
                continue
            raw_time = fields.get("time")
            if isinstance(raw_time, bool) or not isinstance(raw_time, int | float):
                last_consumed_time = None
            else:
                last_consumed_time = float(raw_time)
            if is_duplicate:
                events.append(RouteDataEvent(RouteDataEventCategory.DUPLICATE_DOCUMENT))
                continue
            try:
                normalized = self._normalizer.normalize(
                    principal_uid=principal.uid,
                    fields=LegacyRouteFields.from_mapping(fields),
                )
            except RouteNormalizationError as error:
                events.append(RouteDataEvent(error.category))
                continue
            records.append(normalized.record)
            events.extend(RouteDataEvent(category) for category in normalized.warnings)
        next_cursor = None
        if has_more and last_consumed is not None:
            if last_consumed_time is None:
                raise RouteSourceError("Route source returned an invalid cursor")
            try:
                next_cursor = RouteCursor(last_consumed_time, last_consumed.id)
            except ValueError as error:
                raise RouteSourceError("Route source returned an invalid cursor") from error
        return RoutePage(
            records=tuple(records),
            events=tuple(events),
            next_cursor=next_cursor,
        )
