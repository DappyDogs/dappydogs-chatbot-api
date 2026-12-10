from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import date, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, cast
from unicodedata import combining, normalize

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator, model_validator


def _to_camel(name: str) -> str:
    first, *remaining = name.split("_")
    return first + "".join(part.capitalize() for part in remaining)


class HealthRecordOrigin(StrEnum):
    CHATBOT = "chatbot"
    MOBILE_APP = "mobile_app"
    SYSTEM = "system"


class ProfessionalCredentialType(StrEnum):
    MEXICO_CEDULA_PROFESIONAL = "mexico_cedula_profesional"
    SPAIN_NUMERO_COLEGIADO = "spain_numero_colegiado"


class _HealthModel(BaseModel):
    model_config = ConfigDict(
        alias_generator=lambda name: _to_camel(name),
        populate_by_name=True,
        extra="forbid",
        frozen=True,
        str_strip_whitespace=True,
    )


class Veterinarian(_HealthModel):
    first_name: str = Field(min_length=1, max_length=80)
    last_name: str = Field(min_length=1, max_length=120)
    credential_type: ProfessionalCredentialType
    professional_credential: str = Field(min_length=1, max_length=64)


def pet_id_from_name(name: str) -> str:
    normalized = normalize("NFKD", normalize("NFKD", name).casefold())
    without_accents = "".join(character for character in normalized if not combining(character))
    value = " ".join(without_accents.split())
    if not 1 <= len(value) <= 128 or not any(character.isalnum() for character in value):
        raise ValueError("Invalid pet name")
    return value


class HealthRecordBase(_HealthModel):
    record_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    owner_uid: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9_-]+$")
    pet_id: str = Field(min_length=1, max_length=128)
    schema_version: Literal[2]
    origin: HealthRecordOrigin
    idempotency_key: str = Field(min_length=16, max_length=128, pattern=r"^[A-Za-z0-9:_-]+$")
    created_at: datetime
    updated_at: datetime

    @field_validator("pet_id")
    @classmethod
    def require_normalized_pet_name(cls, value: str) -> str:
        if pet_id_from_name(value) != value:
            raise ValueError("petId must be a normalized pet name")
        return value

    @field_validator("created_at", "updated_at", mode="before")
    @classmethod
    def require_aware_instant(cls, value: Any) -> datetime:
        if not isinstance(value, datetime):
            raise ValueError("audit timestamps must be Firestore timestamps")
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("audit timestamps must be timezone-aware")
        return value

    @model_validator(mode="after")
    def validate_audit_order(self) -> HealthRecordBase:
        if self.updated_at < self.created_at:
            raise ValueError("updatedAt cannot precede createdAt")
        return self


class VaccinationRecord(HealthRecordBase):
    record_type: Literal["vaccination"]
    vaccine_name: str = Field(min_length=1, max_length=120)
    application_date: date
    next_application_date: date | None = None
    batch_number: str = Field(min_length=1, max_length=80)
    vaccine_expiration_date: date
    veterinarian: Veterinarian

    @field_validator(
        "application_date", "next_application_date", "vaccine_expiration_date", mode="before"
    )
    @classmethod
    def validate_civil_dates(cls, value: Any) -> date | None:
        return _civil_date(value)

    @model_validator(mode="after")
    def validate_dates(self) -> VaccinationRecord:
        _require_later_optional(self.application_date, self.next_application_date)
        return self


class DewormingRecord(HealthRecordBase):
    record_type: Literal["deworming"]
    product_name: str = Field(min_length=1, max_length=120)
    application_date: date
    next_application_date: date | None = None
    veterinarian: Veterinarian | None = None

    @field_validator("application_date", "next_application_date", mode="before")
    @classmethod
    def validate_civil_dates(cls, value: Any) -> date | None:
        return _civil_date(value)

    @model_validator(mode="after")
    def validate_dates(self) -> DewormingRecord:
        _require_later_optional(self.application_date, self.next_application_date)
        return self


class MedicationRecord(HealthRecordBase):
    record_type: Literal["medication"]
    medication_name: str = Field(min_length=1, max_length=120)
    start_date: date
    end_date: date | None = None
    veterinarian: Veterinarian | None = None

    @field_validator("start_date", "end_date", mode="before")
    @classmethod
    def validate_civil_dates(cls, value: Any) -> date | None:
        return _civil_date(value)

    @model_validator(mode="after")
    def validate_dates(self) -> MedicationRecord:
        if self.end_date is not None and self.end_date < self.start_date:
            raise ValueError("endDate cannot precede startDate")
        return self


class AppointmentRecord(HealthRecordBase):
    record_type: Literal["appointment"]
    subject: str = Field(min_length=1, max_length=160)
    scheduled_at: datetime
    veterinarian: Veterinarian | None = None

    @field_validator("scheduled_at", mode="before")
    @classmethod
    def require_aware_instant(cls, value: Any) -> datetime:
        if not isinstance(value, datetime):
            raise ValueError("scheduledAt must be a Firestore timestamp")
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("scheduledAt must be timezone-aware")
        return value


HealthRecord = Annotated[
    VaccinationRecord | DewormingRecord | MedicationRecord | AppointmentRecord,
    Field(discriminator="record_type"),
]

_HEALTH_RECORD_ADAPTER: TypeAdapter[HealthRecord] = TypeAdapter(cast(Any, HealthRecord))


def validate_health_record(
    document: Mapping[str, Any],
    *,
    expected_owner_uid: str | None = None,
    expected_record_id: str | None = None,
    expected_pet_id: str | None = None,
) -> HealthRecord:
    record = _HEALTH_RECORD_ADAPTER.validate_python(document)
    if expected_owner_uid is not None and record.owner_uid != expected_owner_uid:
        raise ValueError("health record owner does not match the authenticated principal")
    if expected_record_id is not None and record.record_id != expected_record_id:
        raise ValueError("health record id does not match the document id")
    if expected_pet_id is not None and record.pet_id != expected_pet_id:
        raise ValueError("health record pet does not match the authorized pet")
    return record


def health_record_json_schema() -> Mapping[str, Any]:
    return _HEALTH_RECORD_ADAPTER.json_schema(by_alias=True)


def _require_later_optional(start: date, following: date | None) -> None:
    if following is not None and following <= start:
        raise ValueError("nextApplicationDate must be later than applicationDate")


def _civil_date(value: Any) -> date | None:
    if value is None or type(value) is date:
        return value
    if not isinstance(value, str) or re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) is None:
        raise ValueError("civil dates must use YYYY-MM-DD")
    return date.fromisoformat(value)
