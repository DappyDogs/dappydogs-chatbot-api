from copy import deepcopy
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from dappydogs_chatbot_api.domain.health import (
    AppointmentRecord,
    DewormingRecord,
    MedicationRecord,
    VaccinationRecord,
    health_record_json_schema,
    validate_health_record,
)


def vaccination_document() -> dict[str, object]:
    return {
        "recordId": "health_01",
        "ownerUid": "verified-user",
        "recordType": "vaccination",
        "schemaVersion": 2,
        "petId": "dappy",
        "origin": "chatbot",
        "idempotencyKey": "health:create:0001",
        "createdAt": datetime(2026, 12, 2, 10, tzinfo=UTC),
        "updatedAt": datetime(2026, 12, 2, 10, tzinfo=UTC),
        "vaccineName": "Rabia",
        "applicationDate": "2026-12-01",
        "nextApplicationDate": "2027-12-01",
        "batchNumber": "LOT-2026-001",
        "vaccineExpirationDate": "2027-06-30",
        "veterinarian": {
            "firstName": "Ana",
            "lastName": "García López",
            "credentialType": "spain_numero_colegiado",
            "professionalCredential": "M-12345",
        },
    }


def test_validates_closed_vaccination_contract() -> None:
    result = validate_health_record(vaccination_document())

    assert isinstance(result, VaccinationRecord)
    assert result.record_id == "health_01"
    assert result.application_date.isoformat() == "2026-12-01"


@pytest.mark.parametrize(
    ("specific_fields", "expected_type"),
    [
        (
            {
                "recordType": "deworming",
                "productName": "Producto registrado",
                "applicationDate": "2026-12-01",
                "nextApplicationDate": "2027-03-01",
            },
            DewormingRecord,
        ),
        (
            {
                "recordType": "medication",
                "medicationName": "Medicamento registrado",
                "startDate": "2026-12-01",
                "endDate": "2026-12-10",
            },
            MedicationRecord,
        ),
        (
            {
                "recordType": "appointment",
                "subject": "Revisión veterinaria",
                "scheduledAt": datetime(2026, 12, 10, 17, tzinfo=UTC),
            },
            AppointmentRecord,
        ),
    ],
)
def test_validates_each_supported_record_type(
    specific_fields: dict[str, object], expected_type: type[object]
) -> None:
    document = vaccination_document()
    for field in (
        "vaccineName",
        "applicationDate",
        "nextApplicationDate",
        "batchNumber",
        "vaccineExpirationDate",
        "veterinarian",
    ):
        document.pop(field)
    document.update(specific_fields)

    assert isinstance(validate_health_record(document), expected_type)


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("schemaVersion", 3),
        ("recordType", "unknown"),
        ("applicationDate", "1764547200"),
        ("applicationDate", "01/12/2026"),
        ("createdAt", "2026-12-02T10:00:00Z"),
    ],
)
def test_rejects_unknown_versions_types_and_invalid_temporal_values(
    field: str, value: object
) -> None:
    document = vaccination_document()
    document[field] = value

    with pytest.raises(ValidationError):
        validate_health_record(document)


def test_rejects_unknown_properties() -> None:
    document = vaccination_document()
    document["legacyFlag"] = 1

    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        validate_health_record(document)


def test_rejects_invalid_vaccination_date_order() -> None:
    document = vaccination_document()
    document["nextApplicationDate"] = "2026-12-01"

    with pytest.raises(ValidationError, match="nextApplicationDate"):
        validate_health_record(document)


def test_preserves_historical_expiration_without_clinical_validation() -> None:
    document = vaccination_document()
    document["vaccineExpirationDate"] = "2026-11-30"

    result = validate_health_record(document)

    assert isinstance(result, VaccinationRecord)
    assert result.vaccine_expiration_date.isoformat() == "2026-11-30"


def test_rejects_naive_audit_timestamps() -> None:
    document = vaccination_document()
    document["createdAt"] = datetime(2026, 12, 2, 10)

    with pytest.raises(ValidationError, match="timezone-aware"):
        validate_health_record(document)


def test_rejects_incomplete_veterinarian_identity() -> None:
    document = deepcopy(vaccination_document())
    veterinarian = document["veterinarian"]
    assert isinstance(veterinarian, dict)
    del veterinarian["professionalCredential"]

    with pytest.raises(ValidationError):
        validate_health_record(document)


@pytest.mark.parametrize(
    ("expected_owner_uid", "expected_record_id", "message"),
    [
        ("other-user", "health_01", "owner"),
        ("verified-user", "other-record", "document id"),
    ],
)
def test_rejects_path_identity_mismatches(
    expected_owner_uid: str, expected_record_id: str, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        validate_health_record(
            vaccination_document(),
            expected_owner_uid=expected_owner_uid,
            expected_record_id=expected_record_id,
        )


def test_exposes_versioned_json_schema_with_closed_objects() -> None:
    schema = health_record_json_schema()

    assert schema["oneOf"]
    definitions = schema["$defs"]
    assert definitions["VaccinationRecord"]["additionalProperties"] is False
