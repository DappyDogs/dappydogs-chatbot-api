from dataclasses import dataclass
from datetime import datetime
from typing import Literal, Protocol

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.health import HealthRecord

type HealthRecordType = Literal["vaccination", "deworming", "medication", "appointment"]


class HealthSourceError(Exception):
    """Health records could not be read or decoded safely."""


@dataclass(frozen=True, slots=True)
class HealthCursor:
    owner_uid: str
    pet_id: str
    record_type: HealthRecordType
    record_id: str
    order_value: str | datetime
    upcoming_from: str | datetime | None


@dataclass(frozen=True, slots=True)
class HealthPage:
    records: tuple[HealthRecord, ...]
    next_cursor: HealthCursor | None


class HealthReadRepository(Protocol):
    def list_for(
        self,
        principal: AuthenticatedPrincipal,
        record_type: HealthRecordType,
        *,
        pet_id: str,
        limit: int,
        upcoming_from: str | datetime | None = None,
        cursor: HealthCursor | None = None,
    ) -> HealthPage: ...
