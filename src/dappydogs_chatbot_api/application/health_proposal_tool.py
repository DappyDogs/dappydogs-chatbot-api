from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from re import fullmatch, sub
from types import MappingProxyType
from typing import Literal
from zoneinfo import ZoneInfo

from pydantic import Field

from dappydogs_chatbot_api.application.pending_health import (
    PendingHealthOperations,
    ProposalError,
    ProposalErrorCode,
    ProposalInput,
    ProposalReview,
)
from dappydogs_chatbot_api.application.text import safe_text
from dappydogs_chatbot_api.application.tools import (
    RegisteredConversationTool,
    ToolArguments,
    ToolExecutionError,
    ToolResult,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.health import ProfessionalCredentialType

type _RecordType = Literal["vaccination", "deworming", "medication", "appointment"]


class VeterinarianDraft(ToolArguments):
    firstName: str | None = Field(default=None, min_length=1, max_length=80)
    lastName: str | None = Field(default=None, min_length=1, max_length=120)
    credentialType: ProfessionalCredentialType | None = None
    professionalCredential: str | None = Field(default=None, min_length=1, max_length=64)


class HealthProposalArguments(ToolArguments):
    recordType: _RecordType
    pet_name: str | None = Field(default=None, min_length=1, max_length=120)
    vaccineName: str | None = Field(default=None, min_length=1, max_length=120)
    productName: str | None = Field(default=None, min_length=1, max_length=120)
    medicationName: str | None = Field(default=None, min_length=1, max_length=120)
    subject: str | None = Field(default=None, min_length=1, max_length=160)
    applicationDate: str | None = Field(default=None, description="Civil date YYYY-MM-DD")
    nextApplicationDate: str | None = Field(default=None, description="Civil date YYYY-MM-DD")
    vaccineExpirationDate: str | None = Field(default=None, description="Civil date YYYY-MM-DD")
    startDate: str | None = Field(default=None, description="Civil date YYYY-MM-DD")
    endDate: str | None = Field(default=None, description="Civil date YYYY-MM-DD")
    appointmentDate: str | None = Field(
        default=None, description="Calendar date YYYY-MM-DD or today, tomorrow, day_after_tomorrow"
    )
    appointmentTime: str | None = Field(default=None, description="Local time HH:MM, 24-hour")
    batchNumber: str | None = Field(default=None, min_length=1, max_length=80)
    veterinarian: VeterinarianDraft | None = None


_REQUIRED = {
    "vaccination": ("vaccineName", "applicationDate", "batchNumber", "vaccineExpirationDate"),
    "deworming": ("productName", "applicationDate"),
    "medication": ("medicationName", "startDate"),
    "appointment": ("subject", "appointmentDate", "appointmentTime"),
}
_LABELS = {
    "vaccineName": "nombre de la vacuna",
    "productName": "nombre del antiparasitario",
    "medicationName": "nombre del medicamento",
    "subject": "motivo de la cita",
    "applicationDate": "fecha de aplicación",
    "nextApplicationDate": "fecha de próxima aplicación",
    "vaccineExpirationDate": "fecha de caducidad de la vacuna",
    "startDate": "fecha de inicio",
    "endDate": "fecha de fin",
    "appointmentDate": "fecha de la cita",
    "appointmentTime": "hora de la cita",
    "scheduledAt": "fecha y hora de la cita (hora peninsular española)",
    "batchNumber": "lote",
    "firstName": "nombre del veterinario",
    "lastName": "apellidos del veterinario",
    "credentialType": "tipo de acreditación del veterinario",
    "professionalCredential": "cédula profesional o número de colegiado",
}
_VET_FIELDS = ("firstName", "lastName", "credentialType", "professionalCredential")
_RECORD_LABELS = {
    "vaccination": "vacunación",
    "deworming": "desparasitación",
    "medication": "medicación",
    "appointment": "cita veterinaria",
}
_MADRID = ZoneInfo("Europe/Madrid")
_RELATIVE_DAYS = {"today": 0, "tomorrow": 1, "day_after_tomorrow": 2}


def _appointment_instant(day: str, hour: str, now: datetime) -> datetime:
    if day in _RELATIVE_DAYS:
        civil_date = now.astimezone(_MADRID).date() + timedelta(days=_RELATIVE_DAYS[day])
    elif fullmatch(r"\d{4}-\d{2}-\d{2}", day):
        civil_date = date.fromisoformat(day)
    else:
        raise ValueError("Invalid appointment date")
    if not fullmatch(r"\d{2}:\d{2}", hour):
        raise ValueError("Invalid appointment time")
    local = datetime.combine(civil_date, time.fromisoformat(hour))
    candidates = {
        instant
        for fold in (0, 1)
        if (instant := local.replace(tzinfo=_MADRID, fold=fold).astimezone(UTC))
        .astimezone(_MADRID)
        .replace(tzinfo=None)
        == local
    }
    if len(candidates) != 1:
        raise ValueError("Ambiguous or nonexistent appointment time")
    return candidates.pop()


def _missing_question(missing: list[str]) -> str:
    if missing == ["subject", "appointmentDate", "appointmentTime"]:
        return "¿Cuál es el motivo de la cita y para qué día y hora sería?"
    if missing == ["appointmentDate", "appointmentTime"]:
        return "¿Para qué día y hora sería la cita?"
    if missing == ["appointmentTime"]:
        return "¿A qué hora sería?"
    if missing == ["appointmentDate"]:
        return "¿Qué día sería la cita?"
    if missing == ["subject"]:
        return "¿Cuál es el motivo de la cita?"
    labels = [_LABELS[field] for field in missing]
    joined = f"{', '.join(labels[:-1])} y {labels[-1]}" if len(labels) > 1 else labels[0]
    return f"¿Me indicas {joined}?"


def _review_text(value: str) -> str:
    return sub(r"([\\`*_{}\[\]<>|])", r"\\\1", safe_text(value))


def build_health_proposal_tool(
    operations: PendingHealthOperations,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> RegisteredConversationTool[HealthProposalArguments]:
    def execute(
        principal: AuthenticatedPrincipal,
        arguments: HealthProposalArguments,
        conversation_id: str,
    ) -> ToolResult:
        fields = arguments.model_dump(mode="json", exclude={"pet_name"}, exclude_none=True)
        missing = [field for field in _REQUIRED[arguments.recordType] if field not in fields]
        veterinarian = fields.get("veterinarian")
        if veterinarian is not None or arguments.recordType == "vaccination":
            missing.extend(field for field in _VET_FIELDS if field not in (veterinarian or {}))
        if missing:
            return ToolResult(
                {},
                _missing_question(missing),
                history_summary=(
                    f"Propuesta de {_RECORD_LABELS[arguments.recordType]} incompleta. "
                    f"Pregunta pendiente al usuario: {_missing_question(missing)}"
                ),
            )
        if arguments.recordType == "appointment":
            try:
                fields["scheduledAt"] = _appointment_instant(
                    fields.pop("appointmentDate"), fields.pop("appointmentTime"), now()
                )
            except ValueError:
                return ToolResult(
                    {},
                    "¿Puedes darme otra fecha u hora? Esa combinación no es válida "
                    "o es ambigua en la hora peninsular española.",
                )
        try:
            for value in fields.values():
                if isinstance(value, str):
                    safe_text(value)
            if isinstance(veterinarian, dict):
                for value in veterinarian.values():
                    if isinstance(value, str):
                        safe_text(value)
        except ToolExecutionError:
            return ToolResult(
                {}, "Algún campo de texto está vacío. Revisa los datos de la propuesta."
            )
        try:
            operation = operations.propose(
                principal,
                conversation_id,
                ProposalInput(pet_name=arguments.pet_name, fields=fields),
            )
        except ProposalError as error:
            if error.code is ProposalErrorCode.PET_SELECTION_REQUIRED:
                return ToolResult({}, "¿Para qué mascota quieres preparar el registro?")
            if error.code is ProposalErrorCode.INVALID_RECORD:
                return ToolResult(
                    {},
                    "Hay datos incompatibles en la propuesta. Revisa los campos y las fechas.",
                )
            raise ToolExecutionError("Health proposal could not be prepared") from error
        review_fields = operation.record.model_dump(
            mode="json",
            by_alias=True,
            exclude_none=True,
            exclude={
                "owner_uid",
                "pet_id",
                "record_id",
                "origin",
                "schema_version",
                "idempotency_key",
                "created_at",
                "updated_at",
            },
        )
        pet_name = safe_text(operation.pet_name)
        label = _RECORD_LABELS[operation.record.record_type]
        lines = [f"### Propuesta de {label} · {_review_text(pet_name)}", ""]
        for field in _LABELS:
            value = (
                review_fields.get("veterinarian", {}).get(field)
                if field in _VET_FIELDS
                else review_fields.get(field)
            )
            if isinstance(value, str):
                if field == "scheduledAt":
                    local = datetime.fromisoformat(value).astimezone(_MADRID)
                    value = local.strftime("%d/%m/%Y a las %H:%M")
                lines.append(f"- {_LABELS[field].capitalize()}: {_review_text(value)}")
        lines.extend(("", "Revisa los datos. El registro aún no se ha guardado."))
        review = ProposalReview(
            operation.operation_id,
            operation.version,
            operation.expires_at,
            pet_name,
            MappingProxyType(review_fields),
        )
        return ToolResult(
            {},
            "\n".join(lines),
            history_summary=f"Se presentó una propuesta de {label} para revisión.",
            proposal=review,
        )

    return RegisteredConversationTool(
        "propose_health_record",
        "Only for an explicit new health-record request. Extract only facts supplied by the user "
        "for the current record, including prior answers to missing-field questions. Omit unknown "
        "fields. Never invent dates, medication, or credentials. This prepares a proposal only.",
        HealthProposalArguments,
        execute,
    )
