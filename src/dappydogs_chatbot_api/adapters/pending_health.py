import logging
from collections.abc import Callable, Mapping
from datetime import UTC, date, datetime, timedelta
from hashlib import sha256
from re import fullmatch
from typing import Any
from unicodedata import normalize
from zoneinfo import ZoneInfo

from google.api_core.exceptions import Aborted, AlreadyExists, FailedPrecondition, GoogleAPIError
from google.cloud.firestore import SERVER_TIMESTAMP, Client, Transaction, transactional
from google.cloud.firestore_v1.base_query import FieldFilter
from google.cloud.firestore_v1.document import DocumentReference

from dappydogs_chatbot_api.application.confirm_health import (
    ConfirmHealthCommand,
    HealthConfirmation,
)
from dappydogs_chatbot_api.application.pending_health import (
    HealthUpdateTarget,
    PendingHealthOperation,
    ProposalError,
    ProposalErrorCode,
    ProposalState,
    health_changes,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.health import HealthRecord, validate_health_record

_LOGGER = logging.getLogger(__name__)


def _matches_date(document: Mapping[str, Any], record_type: str, original_date: date) -> bool:
    if record_type == "appointment":
        instant = document.get("scheduledAt")
        return (
            isinstance(instant, datetime)
            and instant.utcoffset() is not None
            and instant.astimezone(ZoneInfo("Europe/Madrid")).date() == original_date
        )
    field = "startDate" if record_type == "medication" else "applicationDate"
    return bool(document.get(field) == original_date.isoformat())


def _label_key(label: str) -> str:
    return normalize("NFC", " ".join(label.casefold().split()))


def _record_document(record: HealthRecord) -> dict[str, Any]:
    document = record.model_dump(mode="json", by_alias=True, exclude_none=True)
    document["createdAt"] = record.created_at
    document["updatedAt"] = record.updated_at
    scheduled = getattr(record, "scheduled_at", None)
    if scheduled is not None:
        document["scheduledAt"] = scheduled
    return document


def _document(operation: PendingHealthOperation) -> dict[str, Any]:
    result = {
        "schemaVersion": 1,
        "ownerUid": operation.owner_uid,
        "conversationId": operation.conversation_id,
        "version": operation.version,
        "state": operation.state.value,
        "createdAt": operation.created_at,
        "updatedAt": operation.updated_at,
        "expiresAt": operation.expires_at,
        "purgeAt": operation.expires_at + timedelta(days=1),
        "petName": operation.pet_name,
        "record": _record_document(operation.record),
    }
    if operation.target is not None:
        result["target"] = {
            "record": _record_document(operation.target.record),
            "revision": operation.target.revision,
        }
    return result


def _decode(owner: str, operation_id: str, document: Mapping[str, Any]) -> PendingHealthOperation:
    try:
        if (
            document["schemaVersion"] != 1
            or document["ownerUid"] != owner
            or type(document["version"]) is not int
            or document["version"] < 1
            or not isinstance(document["conversationId"], str)
        ):
            raise ValueError("Invalid pending document")
        for field in ("createdAt", "updatedAt", "expiresAt"):
            timestamp = document[field]
            if not isinstance(timestamp, datetime) or timestamp.utcoffset() is None:
                raise ValueError("Invalid pending timestamp")
        raw_target = document.get("target")
        target = None
        if raw_target is not None:
            baseline = validate_health_record(raw_target["record"], expected_owner_uid=owner)
            revision = raw_target["revision"]
            if not isinstance(revision, datetime) or revision.utcoffset() is None:
                raise ValueError("Invalid source revision")
            target = HealthUpdateTarget(baseline, revision)
        record = validate_health_record(
            document["record"],
            expected_owner_uid=owner,
            expected_record_id=target.record.record_id if target else operation_id,
            expected_pet_id=target.record.pet_id if target else None,
        )
        if target is not None:
            baseline_document = _record_document(target.record)
            candidate_document = _record_document(record)
            immutable = (
                "ownerUid",
                "petId",
                "recordId",
                "recordType",
                "createdAt",
                "updatedAt",
                "origin",
                "schemaVersion",
                "idempotencyKey",
            )
            if any(baseline_document[key] != candidate_document[key] for key in immutable):
                raise ValueError("Invalid update metadata")
        return PendingHealthOperation(
            operation_id,
            owner,
            document["conversationId"],
            document["version"],
            ProposalState(document["state"]),
            document["createdAt"],
            document["updatedAt"],
            document["expiresAt"],
            record,
            document["petName"],
            target=target,
        )
    except (KeyError, TypeError, ValueError) as error:
        raise ProposalError(ProposalErrorCode.INVALID_RECORD) from error


class FirestorePendingHealthStore:
    def __init__(
        self,
        client: Client,
        *,
        timeout_seconds: float,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._client = client
        self._timeout = timeout_seconds
        self._clock = clock

    def _ref(self, owner_uid: str, operation_id: str) -> DocumentReference:
        if not fullmatch(r"[A-Za-z0-9_-]{1,128}", owner_uid) or not fullmatch(
            r"[a-f0-9]{32}", operation_id
        ):
            raise ProposalError(ProposalErrorCode.NOT_FOUND)
        return self._client.document("Users", owner_uid, "pendingHealthOperations", operation_id)

    def find_target(
        self,
        owner_uid: str,
        pet_id: str,
        record_type: str,
        label: str | None,
        original_date: date | None,
    ) -> HealthUpdateTarget:
        name_field = {
            "appointment": "subject",
            "vaccination": "vaccineName",
            "deworming": "productName",
            "medication": "medicationName",
        }.get(record_type)
        if not fullmatch(r"[A-Za-z0-9_-]{1,128}", owner_uid) or name_field is None:
            raise ProposalError(ProposalErrorCode.NOT_FOUND)
        try:
            query = (
                self._client.collection("Users", owner_uid, "healthRecords")
                .where(filter=FieldFilter("petId", "==", pet_id))
                .where(filter=FieldFilter("recordType", "==", record_type))
            )
            matches = tuple(query.limit(51).stream(timeout=self._timeout, retry=None))
            if len(matches) > 50:
                raise ProposalError(ProposalErrorCode.RECORD_SELECTION_REQUIRED)
            if original_date is not None:
                matches = tuple(
                    snapshot
                    for snapshot in matches
                    if _matches_date(snapshot.to_dict() or {}, record_type, original_date)
                )
            if label is not None:
                key = _label_key(label)
                matches = tuple(
                    snapshot
                    for snapshot in matches
                    if isinstance(value := (snapshot.to_dict() or {}).get(name_field), str)
                    and _label_key(value) == key
                )
            if not matches:
                raise ProposalError(ProposalErrorCode.NOT_FOUND)
            if len(matches) != 1:
                choices = []
                for snapshot in matches[:5]:
                    data = snapshot.to_dict() or {}
                    name = data.get(name_field)
                    if not isinstance(name, str) or not name.strip():
                        continue
                    if record_type == "appointment":
                        scheduled_at = data.get("scheduledAt")
                        day = (
                            scheduled_at.astimezone(ZoneInfo("Europe/Madrid")).date().isoformat()
                            if isinstance(scheduled_at, datetime)
                            else None
                        )
                    else:
                        day = data.get(
                            "startDate" if record_type == "medication" else "applicationDate"
                        )
                    choices.append(f"{name} ({day})" if isinstance(day, str) else name)
                raise ProposalError(
                    ProposalErrorCode.RECORD_SELECTION_REQUIRED, choices=tuple(choices)
                )
            snapshot = matches[0]
            if snapshot.update_time is None:
                raise ProposalError(ProposalErrorCode.INVALID_RECORD)
            return HealthUpdateTarget(
                validate_health_record(
                    snapshot.to_dict() or {},
                    expected_owner_uid=owner_uid,
                    expected_record_id=snapshot.id,
                    expected_pet_id=pet_id,
                ),
                snapshot.update_time,
            )
        except GoogleAPIError as error:
            raise ProposalError(ProposalErrorCode.SOURCE_UNAVAILABLE) from error
        except ValueError as error:
            raise ProposalError(ProposalErrorCode.INVALID_RECORD) from error

    def create(self, operation: PendingHealthOperation) -> None:
        try:
            self._ref(operation.owner_uid, operation.operation_id).create(
                _document(operation), timeout=self._timeout, retry=None
            )
        except GoogleAPIError as error:
            raise ProposalError(ProposalErrorCode.SOURCE_UNAVAILABLE) from error

    def get(self, owner_uid: str, operation_id: str) -> PendingHealthOperation | None:
        try:
            snapshot = self._ref(owner_uid, operation_id).get(timeout=self._timeout, retry=None)
            data = snapshot.to_dict()
            return _decode(owner_uid, operation_id, data) if data is not None else None
        except GoogleAPIError as error:
            raise ProposalError(ProposalErrorCode.SOURCE_UNAVAILABLE) from error

    def replace(self, previous: PendingHealthOperation, updated: PendingHealthOperation) -> None:
        reference = self._ref(previous.owner_uid, previous.operation_id)

        @transactional
        def update(transaction: Transaction) -> None:
            data = reference.get(transaction=transaction, timeout=self._timeout).to_dict()
            if data is None:
                raise ProposalError(ProposalErrorCode.NOT_FOUND)
            current = _decode(previous.owner_uid, previous.operation_id, data)
            if current.version != previous.version:
                raise ProposalError(ProposalErrorCode.STALE_VERSION)
            if current.state is not ProposalState.PENDING:
                raise ProposalError(ProposalErrorCode.NOT_PENDING)
            if current.expires_at <= self._clock():
                raise ProposalError(ProposalErrorCode.EXPIRED)
            transaction.set(reference, _document(updated))

        try:
            update(self._client.transaction())
        except (GoogleAPIError, ValueError) as error:
            raise ProposalError(ProposalErrorCode.SOURCE_UNAVAILABLE) from error

    def confirm(
        self, principal: AuthenticatedPrincipal, command: ConfirmHealthCommand
    ) -> HealthConfirmation:
        try:
            result = self._confirm(principal.uid, command)
        except ProposalError as error:
            _LOGGER.info("health_confirmation=%s", error.code.value)
            raise
        _LOGGER.info("health_confirmation=%s", "replayed" if result.replayed else "created")
        return result

    def _confirm(self, owner: str, command: ConfirmHealthCommand) -> HealthConfirmation:
        proposal_ref = self._ref(owner, command.operation_id)
        key = sha256(command.idempotency_key.encode()).hexdigest()
        receipt_ref = self._client.document("Users", owner, "healthConfirmations", key)

        def commit() -> HealthConfirmation:
            receipt = receipt_ref.get(timeout=self._timeout, retry=None).to_dict()
            snapshot = proposal_ref.get(timeout=self._timeout, retry=None)
            proposal_data = snapshot.to_dict()
            if (
                proposal_data is None
                or proposal_data.get("conversationId") != command.conversation_id
            ):
                raise ProposalError(ProposalErrorCode.NOT_FOUND)
            operation = _decode(owner, command.operation_id, proposal_data)
            if operation.version != command.version:
                raise ProposalError(ProposalErrorCode.STALE_VERSION)
            if receipt is not None:
                if (
                    receipt.get("operationId") != operation.operation_id
                    or receipt.get("version") != operation.version
                    or operation.state is not ProposalState.CONSUMED
                ):
                    raise ProposalError(ProposalErrorCode.IDEMPOTENCY_CONFLICT)
                return HealthConfirmation(operation.record.record_id, replayed=True)
            if operation.state is ProposalState.CONSUMED:
                if proposal_data.get("confirmationKeyHash") == key:
                    return HealthConfirmation(operation.record.record_id, replayed=True)
                raise ProposalError(ProposalErrorCode.IDEMPOTENCY_CONFLICT)
            if operation.state is ProposalState.EXPIRED or operation.expires_at <= self._clock():
                raise ProposalError(ProposalErrorCode.EXPIRED)
            if operation.state is not ProposalState.PENDING:
                raise ProposalError(ProposalErrorCode.NOT_PENDING)
            record = _record_document(operation.record)
            batch = self._client.batch()
            record_ref = self._client.document(
                "Users", owner, "healthRecords", operation.record.record_id
            )
            if operation.target is None:
                record.update(createdAt=SERVER_TIMESTAMP, updatedAt=SERVER_TIMESTAMP)
                batch.create(record_ref, record)
            else:
                original = record_ref.get(timeout=self._timeout, retry=None)
                if original.update_time != operation.target.revision:
                    raise ProposalError(ProposalErrorCode.RECORD_CHANGED)
                diff = health_changes(operation.target.record, operation.record)
                if not diff:
                    raise ProposalError(ProposalErrorCode.INVALID_RECORD)
                updates = {key: record.get(key) for key in diff}
                updates["updatedAt"] = SERVER_TIMESTAMP
                batch.update(
                    record_ref,
                    updates,
                    option=self._client.write_option(last_update_time=operation.target.revision),
                )
            batch.create(
                receipt_ref,
                {
                    "operationId": operation.operation_id,
                    "version": operation.version,
                    "purgeAt": proposal_data["purgeAt"],
                },
            )
            batch.update(
                proposal_ref,
                {
                    "state": ProposalState.CONSUMED.value,
                    "updatedAt": SERVER_TIMESTAMP,
                    "confirmationKeyHash": key,
                },
                option=self._client.write_option(last_update_time=snapshot.update_time),
            )
            batch.commit(timeout=self._timeout, retry=None)
            return HealthConfirmation(operation.record.record_id, replayed=False)

        last_error: GoogleAPIError | None = None
        for _ in range(3):
            try:
                return commit()
            except (Aborted, AlreadyExists, FailedPrecondition) as error:
                last_error = error
            except GoogleAPIError as error:
                raise ProposalError(ProposalErrorCode.SOURCE_UNAVAILABLE) from error
        raise ProposalError(ProposalErrorCode.SOURCE_UNAVAILABLE) from last_error
