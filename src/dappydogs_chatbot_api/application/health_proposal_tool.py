from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from re import fullmatch, sub
from types import MappingProxyType
from typing import Literal
from unicodedata import combining, normalize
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
from dappydogs_chatbot_api.domain.conversation import ToolCall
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
        default=None,
        description="Date as stated: D/M[/YY or YYYY], YYYY-MM-DD, relative day or weekday",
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
_WEEKDAYS = ("lunes", "martes", "miercoles", "jueves", "viernes", "sabado", "domingo")
_NUMERIC_DATE = (
    r"(?:(?:el dia|el|dia) )?([0-9]{1,2})/([0-9]{1,2})"
    r"(?:/([0-9]{4}|[0-9]{2})|( del ano que viene| del proximo ano))?"
)
_WEEKDAY = rf"(?:(?:el|este|proximo) )?({'|'.join(_WEEKDAYS)})(?: que viene)?"
_RELATIVE_DATE = r"(hoy|manana|(?:pasado ){1,6}manana)"


def _date_text(value: str) -> str:
    plain = "".join(char for char in normalize("NFKD", value.casefold()) if not combining(char))
    return " ".join(plain.strip(" ¡!¿?.,").split())


def _civil_appointment_date(value: str, today: date) -> date:
    text = _date_text(value)
    if fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text):
        return date.fromisoformat(text)
    numeric = fullmatch(_NUMERIC_DATE, text)
    if numeric:
        day, month, year, next_year = numeric.groups()
        if year is None:
            resolved_year = today.year + int(next_year is not None)
        else:
            resolved_year = int(year) + (2000 if len(year) == 2 else 0)
        return date(resolved_year, int(month), int(day))
    if text in _RELATIVE_DAYS:
        return today + timedelta(days=_RELATIVE_DAYS[text])
    if fullmatch(_RELATIVE_DATE, text):
        return today + timedelta(days=0 if text == "hoy" else len(text.split()))
    weekday = fullmatch(_WEEKDAY, text)
    if weekday:
        offset = (_WEEKDAYS.index(weekday[1]) - today.weekday()) % 7
        if not offset and (text.startswith("proximo ") or text.endswith(" que viene")):
            offset = 7
        return today + timedelta(days=offset)
    raise ValueError("Invalid appointment date")


def continue_appointment_date(message: str, pending: ToolCall | None) -> ToolCall | None:
    if pending is None or pending.name != "propose_health_record":
        return None
    text = _date_text(message)
    if not (
        fullmatch(_NUMERIC_DATE, text)
        or fullmatch(_WEEKDAY, text)
        or fullmatch(_RELATIVE_DATE, text)
        or fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", text)
    ):
        return None
    return ToolCall(pending.name, {**pending.arguments, "appointmentDate": text})


def _appointment_instant(day: str, hour: str, now: datetime) -> datetime:
    civil_date = _civil_appointment_date(day, now.astimezone(_MADRID).date())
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
                pending_follow_up=(
                    ToolCall("propose_health_record", arguments.model_dump(exclude_none=True))
                    if missing == ["appointmentDate"]
                    else None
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
                    pending_follow_up=ToolCall(
                        "propose_health_record",
                        arguments.model_dump(exclude={"appointmentDate"}, exclude_none=True),
                    ),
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
