from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from re import fullmatch
from threading import RLock
from typing import Literal, Protocol
from unicodedata import combining, normalize
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.health import (
    HealthRecord,
    pet_id_from_name,
    validate_health_record,
)
from dappydogs_chatbot_api.ports.pets import RegisteredPetsRepository, RegisteredPetsSourceError

_SERVER_FIELDS = frozenset(
    {
        "ownerUid",
        "owner_uid",
        "petId",
        "pet_id",
        "recordId",
        "record_id",
        "schemaVersion",
        "schema_version",
        "origin",
        "idempotencyKey",
        "idempotency_key",
        "createdAt",
        "created_at",
        "updatedAt",
        "updated_at",
    }
)


def _normalized_approval(message: str) -> str:
    normalized = "".join(
        character for character in normalize("NFKD", message.casefold()) if not combining(character)
    )
    return " ".join(normalized.strip(" ¡!¿?.,").split())


def explicitly_confirms_proposal(message: str) -> bool:
    return (
        fullmatch(
            r"(?:si[ ,]+)?(?:confirmo|guardalo|guarda la cita|guarda el registro)",
            _normalized_approval(message),
        )
        is not None
    )


def acknowledges_proposal(message: str) -> bool:
    return (
        fullmatch(
            r"(?:si[ ,]+)?(?:son correctos|los datos son correctos|es correcto|"
            r"(?:todo )?esta (?:bien|correcto)|correcto|de acuerdo|confirmo|"
            r"(?:si[ ,]+)?(?:guardalo|guarda la cita|guarda el registro)|si)",
            _normalized_approval(message),
        )
        is not None
    )


class ProposalInput(BaseModel):
    """Untrusted extraction output. Record-specific validation is performed by the service."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    pet_name: str | None = Field(default=None, min_length=1, max_length=120)
    fields: dict[str, object] = Field(max_length=16)


class ProposalState(StrEnum):
    PENDING = "pending"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
    CONSUMED = "consumed"


class ProposalErrorCode(StrEnum):
    NOT_FOUND = "not_found"
    STALE_VERSION = "stale_version"
    EXPIRED = "expired"
    NOT_PENDING = "not_pending"
    INVALID_RECORD = "invalid_record"
    PET_SELECTION_REQUIRED = "pet_selection_required"
    PET_SOURCE_UNAVAILABLE = "pet_source_unavailable"
    CAPACITY_REACHED = "capacity_reached"
    IDEMPOTENCY_CONFLICT = "idempotency_conflict"
    SOURCE_UNAVAILABLE = "source_unavailable"


class ProposalError(Exception):
    def __init__(self, code: ProposalErrorCode) -> None:
        self.code = code
        super().__init__(code.value)


@dataclass(frozen=True, slots=True)
class PendingHealthOperation:
    operation_id: str
    owner_uid: str
    conversation_id: str
    version: int
    state: ProposalState
    created_at: datetime
    updated_at: datetime
    expires_at: datetime
    record: HealthRecord
    pet_name: str
    schema_version: Literal[1] = 1


@dataclass(frozen=True, slots=True)
class ProposalReview:
    operation_id: str
    version: int
    expires_at: datetime
    pet_name: str
    fields: Mapping[str, object]


class PendingHealthStore(Protocol):
    def create(self, operation: PendingHealthOperation) -> None: ...

    def get(self, owner_uid: str, operation_id: str) -> PendingHealthOperation | None: ...

    def replace(
        self, previous: PendingHealthOperation, updated: PendingHealthOperation
    ) -> None: ...


class PendingHealthOperations:
    """Process-local proposal storage. Final writes require a transactional adapter."""

    def __init__(
        self,
        pets: RegisteredPetsRepository,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
        ttl: timedelta = timedelta(minutes=15),
        capacity: int = 1024,
        store: PendingHealthStore | None = None,
    ) -> None:
        if ttl <= timedelta(0) or capacity < 1:
            raise ValueError("Invalid pending operations storage configuration")
        self._pets = pets
        self._clock = clock
        self._ttl = ttl
        self._capacity = capacity
        self._store = store
        self._operations: dict[str, PendingHealthOperation] = {}
        self._lock = RLock()

    def propose(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        draft: ProposalInput,
    ) -> PendingHealthOperation:
        if not fullmatch(r"[A-Za-z0-9_-]{1,128}", conversation_id):
            raise ProposalError(ProposalErrorCode.INVALID_RECORD)
        operation_id = uuid4().hex
        pet_id, pet_name = self._resolve_pet(principal, draft.pet_name)
        with self._lock:
            now = self._now()
            self.prune()
            if len(self._operations) >= self._capacity:
                raise ProposalError(ProposalErrorCode.CAPACITY_REACHED)
            operation = PendingHealthOperation(
                operation_id,
                principal.uid,
                conversation_id,
                1,
                ProposalState.PENDING,
                now,
                now,
                now + self._ttl,
                self._record(draft.fields, principal.uid, pet_id, operation_id, now, now),
                pet_name,
            )
            if self._store is None:
                self._operations[operation_id] = operation
            else:
                self._store.create(operation)
            return operation

    def get(
        self, principal: AuthenticatedPrincipal, conversation_id: str, operation_id: str
    ) -> PendingHealthOperation:
        with self._lock:
            return self._get(principal, conversation_id, operation_id, self._now())

    def edit(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        operation_id: str,
        expected_version: int,
        fields: Mapping[str, object],
    ) -> PendingHealthOperation:
        with self._lock:
            now = self._now()
            operation = self._current(
                principal, conversation_id, operation_id, expected_version, now
            )
            record = self._record(
                fields,
                principal.uid,
                operation.record.pet_id,
                operation_id,
                operation.created_at,
                now,
            )
            if record.record_type != operation.record.record_type:
                raise ProposalError(ProposalErrorCode.INVALID_RECORD)
            edited = replace(
                operation, version=operation.version + 1, updated_at=now, record=record
            )
            self._replace(operation, edited)
            return edited

    def cancel(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        operation_id: str,
        expected_version: int,
    ) -> PendingHealthOperation:
        with self._lock:
            now = self._now()
            operation = self._current(
                principal, conversation_id, operation_id, expected_version, now
            )
            cancelled = replace(operation, state=ProposalState.CANCELLED, updated_at=now)
            self._replace(operation, cancelled)
            return cancelled

    def for_confirmation(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        operation_id: str,
        expected_version: int,
    ) -> PendingHealthOperation:
        """Check eligibility. The persistence transaction must recheck and consume atomically."""
        with self._lock:
            return self._current(
                principal, conversation_id, operation_id, expected_version, self._now()
            )

    def prune(self) -> None:
        with self._lock:
            now = self._now()
            self._operations = {
                key: value
                for key, value in self._operations.items()
                if now < value.expires_at + self._ttl
            }

    def _now(self) -> datetime:
        instant = self._clock()
        if instant.utcoffset() is None:
            raise ValueError("Proposal clock must be timezone aware")
        return instant.astimezone(UTC)

    def _get(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        operation_id: str,
        now: datetime,
    ) -> PendingHealthOperation:
        operation = (
            self._operations.get(operation_id)
            if self._store is None
            else self._store.get(principal.uid, operation_id)
        )
        if (
            operation is None
            or operation.owner_uid != principal.uid
            or operation.conversation_id != conversation_id
        ):
            raise ProposalError(ProposalErrorCode.NOT_FOUND)
        if now >= operation.expires_at + self._ttl:
            if self._store is None:
                del self._operations[operation_id]
            raise ProposalError(ProposalErrorCode.NOT_FOUND)
        if operation.state is ProposalState.PENDING and now >= operation.expires_at:
            operation = replace(operation, state=ProposalState.EXPIRED, updated_at=now)
            if self._store is None:
                self._operations[operation_id] = operation
        return operation

    def _replace(self, previous: PendingHealthOperation, updated: PendingHealthOperation) -> None:
        if self._store is None:
            self._operations[updated.operation_id] = updated
        else:
            self._store.replace(previous, updated)

    def _current(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        operation_id: str,
        expected_version: int,
        now: datetime,
    ) -> PendingHealthOperation:
        operation = self._get(principal, conversation_id, operation_id, now)
        if operation.state is ProposalState.EXPIRED:
            raise ProposalError(ProposalErrorCode.EXPIRED)
        if operation.state is not ProposalState.PENDING:
            raise ProposalError(ProposalErrorCode.NOT_PENDING)
        if type(expected_version) is not int or expected_version != operation.version:
            raise ProposalError(ProposalErrorCode.STALE_VERSION)
        return operation

    def _resolve_pet(
        self, principal: AuthenticatedPrincipal, requested: str | None
    ) -> tuple[str, str]:
        try:
            directory = self._pets.list_for(principal)
        except RegisteredPetsSourceError as error:
            raise ProposalError(ProposalErrorCode.PET_SOURCE_UNAVAILABLE) from error
        try:
            requested_key = pet_id_from_name(requested) if requested is not None else None
            matches = [
                (pet_id_from_name(pet.name), pet.name)
                for pet in directory.pets
                if pet.name is not None
                and (requested_key is None or pet_id_from_name(pet.name) == requested_key)
            ]
        except ValueError as error:
            raise ProposalError(ProposalErrorCode.PET_SELECTION_REQUIRED) from error
        if (
            directory.total_count == len(directory.pets)
            and len(matches) == 1
            and (requested_key is not None or directory.total_count == 1)
        ):
            return matches[0]
        raise ProposalError(ProposalErrorCode.PET_SELECTION_REQUIRED)

    @staticmethod
    def _record(
        fields: Mapping[str, object],
        owner: str,
        pet_id: str,
        identifier: str,
        created_at: datetime,
        updated_at: datetime,
    ) -> HealthRecord:
        if len(fields) > 16 or not _SERVER_FIELDS.isdisjoint(fields):
            raise ProposalError(ProposalErrorCode.INVALID_RECORD)
        payload = dict(fields)
        try:
            scheduled = payload.get("scheduledAt")
            if isinstance(scheduled, str):
                if not fullmatch(
                    r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?"
                    r"(?:Z|[+-]\d{2}:\d{2})",
                    scheduled,
                ):
                    raise ValueError("Invalid appointment instant")
                payload["scheduledAt"] = datetime.fromisoformat(scheduled).astimezone(UTC)
            return validate_health_record(
                {
                    **payload,
                    "schemaVersion": 2,
                    "recordId": identifier,
                    "ownerUid": owner,
                    "petId": pet_id,
                    "origin": "chatbot",
                    "idempotencyKey": identifier,
                    "createdAt": created_at,
                    "updatedAt": updated_at,
                }
            )
        except (ValidationError, ValueError, OverflowError) as error:
            raise ProposalError(ProposalErrorCode.INVALID_RECORD) from error
