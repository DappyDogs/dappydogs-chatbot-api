from datetime import datetime
from re import fullmatch

from google.api_core.exceptions import GoogleAPIError
from google.auth.exceptions import GoogleAuthError
from google.cloud.firestore import Client
from google.cloud.firestore_v1.base_query import FieldFilter

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.health import pet_id_from_name, validate_health_record
from dappydogs_chatbot_api.ports.health import (
    HealthCursor,
    HealthPage,
    HealthRecordType,
    HealthSourceError,
)

_ID_PATTERN = r"[A-Za-z0-9_-]{1,128}"


_ORDER_FIELDS: dict[HealthRecordType, str] = {
    "vaccination": "applicationDate",
    "deworming": "applicationDate",
    "medication": "startDate",
    "appointment": "scheduledAt",
}


class FirestoreHealthReadRepository:
    def __init__(self, client: Client, *, timeout_seconds: float) -> None:
        self._client = client
        self._timeout_seconds = timeout_seconds

    def list_for(
        self,
        principal: AuthenticatedPrincipal,
        record_type: HealthRecordType,
        *,
        pet_id: str,
        limit: int,
        upcoming_from: str | datetime | None = None,
        cursor: HealthCursor | None = None,
    ) -> HealthPage:
        if not fullmatch(_ID_PATTERN, principal.uid):
            raise HealthSourceError("Invalid health record scope")
        try:
            if pet_id_from_name(pet_id) != pet_id:
                raise ValueError("Invalid pet key")
        except ValueError as error:
            raise HealthSourceError("Invalid health record scope") from error
        if not 1 <= limit <= 20 or (upcoming_from is not None and record_type == "medication"):
            raise HealthSourceError("Invalid health record query")
        if cursor is not None and (
            cursor.owner_uid != principal.uid
            or cursor.pet_id != pet_id
            or cursor.record_type != record_type
            or cursor.upcoming_from != upcoming_from
            or not fullmatch(r"[A-Za-z0-9_-]{1,128}", cursor.record_id)
        ):
            raise HealthSourceError("Invalid health record cursor")
        field = _ORDER_FIELDS[record_type]
        direction = "ASCENDING" if record_type == "appointment" else "DESCENDING"
        collection = self._client.collection("Users", principal.uid, "healthRecords")
        query = collection.where(filter=FieldFilter("recordType", "==", record_type))
        query = query.where(filter=FieldFilter("petId", "==", pet_id))
        if upcoming_from is not None:
            if record_type != "appointment":
                field = "nextApplicationDate"
            direction = "ASCENDING"
            query = query.where(filter=FieldFilter(field, ">=", upcoming_from))
        query = query.order_by(field, direction).order_by("__name__", direction)
        if cursor is not None:
            query = query.start_after(
                {field: cursor.order_value, "__name__": collection.document(cursor.record_id)}
            )
        try:
            snapshots = tuple(
                query.limit(limit + 1).stream(timeout=self._timeout_seconds, retry=None)
            )
            records = []
            anchor = None
            for snapshot in snapshots[:limit]:
                document = snapshot.to_dict() or {}
                record = validate_health_record(
                    document,
                    expected_owner_uid=principal.uid,
                    expected_record_id=snapshot.id,
                    expected_pet_id=pet_id,
                )
                value = document.get(field)
                expected_type = datetime if record_type == "appointment" else str
                if record.record_type != record_type or not isinstance(value, expected_type):
                    raise ValueError("Invalid health record order field")
                records.append(record)
                anchor = HealthCursor(
                    principal.uid, pet_id, record_type, snapshot.id, value, upcoming_from
                )
        except (GoogleAPIError, GoogleAuthError, ValueError) as error:
            raise HealthSourceError("Health records could not be read") from error
        return HealthPage(tuple(records), anchor if len(snapshots) > limit else None)
