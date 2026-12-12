from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from re import IGNORECASE, escape, fullmatch, search, sub
from types import MappingProxyType
from typing import Literal
from unicodedata import combining, normalize
from zoneinfo import ZoneInfo

from pydantic import Field

from dappydogs_chatbot_api.application.pending_health import (
    HealthUpdateSource,
    PendingHealthOperations,
    ProposalError,
    ProposalErrorCode,
    ProposalInput,
    ProposalReview,
    health_changes,
)
from dappydogs_chatbot_api.application.text import safe_text
from dappydogs_chatbot_api.application.tools import (
    RegisteredConversationTool,
    ToolArguments,
    ToolExecutionError,
    ToolResult,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import (
    ConversationMessage,
    HealthFlowContext,
    MessageRole,
    ToolCall,
)
from dappydogs_chatbot_api.domain.health import AppointmentRecord, ProfessionalCredentialType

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
    if not fullmatch(r"\d{2}:\d{2}(?::\d{2}(?:\.\d{1,6})?)?", hour):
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
                health_flow=HealthFlowContext(
                    arguments.recordType, "collect_create", missing_fields=tuple(missing)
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
                    health_flow=HealthFlowContext(
                        arguments.recordType,
                        "collect_create",
                        missing_fields=("appointmentDate", "appointmentTime"),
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
            health_flow=HealthFlowContext(arguments.recordType, "review"),
        )

    return RegisteredConversationTool(
        "propose_health_record",
        "Only for an explicit new health-record request. Extract only facts supplied by the user "
        "for the current record, including prior answers to missing-field questions. Omit unknown "
        "fields. Never invent dates, medication, or credentials. This prepares a proposal only.",
        HealthProposalArguments,
        execute,
    )


class HealthUpdateArguments(HealthProposalArguments):
    requested_field: Literal["appointment_time"] | None = None
    target_label: str | None = Field(
        default=None,
        min_length=1,
        max_length=160,
        description="Exact existing label, for example the subject of the existing appointment.",
    )
    target_date: str | None = Field(
        default=None,
        max_length=80,
        description="Original date, never the proposed new date.",
    )
    appointmentShiftDays: int | None = Field(
        default=None,
        strict=True,
        ge=-365,
        le=365,
        description="Day offset from the stored appointment, not from today.",
    )


def health_update_intent(
    message: str,
    previous: ConversationMessage | None,
) -> _RecordType | None:
    current = _date_text(message)
    flow = previous.health_flow if previous is not None else None
    topic = (
        _date_text(previous.content)
        if previous is not None and previous.role is MessageRole.ASSISTANT
        else ""
    )
    explicit = search(
        r"\b(?:modific\w*|cambi\w*|mov\w*|reprogram\w*|edit\w*|corrig\w*|"
        r"corregir|actualiz\w*|aplaz\w*|adelant\w*|retras\w*)\b",
        current,
    )
    continuing_edit = flow is not None and flow.stage in {
        "select_target",
        "describe_change",
        "supply_time",
    }
    follow_up = (continuing_edit or topic.startswith("el usuario quiere modificar ")) and fullmatch(
        r"(?:(?:solo )?la hora.*|a las .+|para el .+|"
        r"(?:el|la) (?!.*\b(?:cuantas?|cuales?|dime)\b).{1,100})",
        current,
    )
    if not (explicit or follow_up):
        return None
    labels: tuple[tuple[str, _RecordType], ...] = (
        (r"citas?|revision|revisiones|consultas? veterinarias?", "appointment"),
        (r"vacunas?|vacinas?|vacunacion", "vaccination"),
        (r"desparasitacion(?:es)?|antiparasitarios?", "deworming"),
        (r"medicamentos?|medicacion(?:es)?", "medication"),
    )
    if search(r"\b(?:que pasaria|como puedo|como se|si quisiera|si quiero)\b", current):
        return None
    candidates = [kind for pattern, kind in labels if search(rf"\b(?:{pattern})\b", current)]
    if not candidates:
        if flow is not None:
            return flow.record_type
        if topic.startswith(("se mostraron registros de ", "el usuario quiere modificar ")):
            candidates = [kind for pattern, kind in labels if search(rf"\b(?:{pattern})\b", topic)]
    return candidates[0] if len(set(candidates)) == 1 else None


def ground_health_update(call: ToolCall, message: str, previous: ToolCall | None) -> ToolCall:
    """Keep record selectors tied to what the user actually identified."""
    arguments = dict(call.arguments)
    if "appointmentTime" not in arguments and arguments.get("recordType") == "appointment":
        hour = fullmatch(
            r"(?:(?:la hora,? )?a las )([0-9]{1,2})[:.]([0-9]{2})[.!]?",
            message.casefold().strip(),
        )
        if hour:
            arguments["appointmentTime"] = f"{int(hour[1]):02}:{hour[2]}"
    current = _date_text(message)
    if "appointmentTime" not in arguments and arguments.get("recordType") == "appointment":
        hours = "una dos tres cuatro cinco seis siete ocho nueve diez once doce".split()
        spoken = fullmatch(
            rf"(?:(?:solo )?la hora,? )?(?:que sea )?(?:sobre |a )?las ({'|'.join(hours)})"
            r"(?: y (media|cuarto))? de la (manana|tarde|noche)",
            current,
        )
        if spoken:
            hour_number = hours.index(spoken[1]) + 1
            if spoken[3] != "manana" and hour_number < 12:
                hour_number += 12
            minutes = {None: 0, "media": 30, "cuarto": 15}[spoken[2]]
            arguments["appointmentTime"] = f"{hour_number:02}:{minutes:02}"
    label = arguments.get("target_label")
    if isinstance(label, str):
        label = sub(
            r"^(?:(?:la|el) )?(?:(?:cita(?: veterinaria)?|vacuna|vacina|medicamento|"
            r"desparasitacion) (?:de )?)",
            "",
            label.strip(),
            flags=IGNORECASE,
        )
    active = (
        previous is not None
        and previous.name == call.name
        and previous.arguments.get("recordType") == arguments.get("recordType")
        and (
            not search(r"\b(?:modific\w*|cambi\w*|edit\w*|actualiz\w*|reprogram\w*)\b", current)
            or bool(fullmatch(r"(?:cambia|corrige|actualiza) el lote a [\w-]{1,80}", current))
        )
    )
    correction = bool(search(r"\b(?:la otra|el otro|no he dicho|no esa|no ese)\b", current))
    selected_option = (
        fullmatch(
            r"(?:la|el) (?:de\s+)?([^?!,;]{1,160})",
            message.strip().rstrip(".!?"),
            IGNORECASE,
        )
        if active
        and not correction
        and previous is not None
        and previous.arguments.get("target_label") is None
        else None
    )
    if selected_option is not None:
        label = selected_option[1].strip()
    if (
        not correction
        and isinstance(label, str)
        and label.strip()
        and search(rf"(?<!\w){escape(_date_text(label))}(?!\w)", current)
    ):
        arguments["target_label"] = label
    elif (
        not correction
        and active
        and previous is not None
        and previous.arguments.get("target_label") is not None
    ):
        arguments["target_label"] = previous.arguments["target_label"]
    else:
        arguments.pop("target_label", None)
    if active and previous is not None and "target_date" not in arguments:
        if "target_date" in previous.arguments:
            arguments["target_date"] = previous.arguments["target_date"]
    if not active and not search(
        r"\d|\b(?:hoy|manana|lunes|martes|miercoles|jueves|viernes|sabado|domingo)\b", current
    ):
        arguments.pop("target_date", None)
    if fullmatch(r"(?:la )?hora", current):
        arguments = {
            key: value
            for key, value in arguments.items()
            if key in {"recordType", "pet_name", "target_label", "target_date"}
        }
        arguments["requested_field"] = "appointment_time"
    else:
        arguments.pop("requested_field", None)
    return ToolCall(call.name, arguments, call.call_id)


def is_health_only_query(message: str) -> bool:
    text = _date_text(message)
    return bool(
        search(
            r"\b(?:citas?|vacunas?|vacinas?|vacunacion|desparasitaciones?|medicaciones?)\b",
            text,
        )
        and not search(
            r"\b(?:paseos?|caminatas?|rutas?|distancia|kilometros?|actividad|"
            r"camine|recorri|andar|anduve|pasead\w*)\b",
            text,
        )
    )


def build_health_update_tool(
    operations: PendingHealthOperations,
    source: HealthUpdateSource,
    *,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> RegisteredConversationTool[HealthUpdateArguments]:
    def execute(
        principal: AuthenticatedPrincipal,
        arguments: HealthUpdateArguments,
        conversation_id: str,
    ) -> ToolResult:
        instant = now()
        label = _RECORD_LABELS[arguments.recordType]
        edit_summary = f"El usuario quiere modificar un registro de {label}."
        try:
            original_date = (
                _civil_appointment_date(arguments.target_date, instant.astimezone(_MADRID).date())
                if arguments.target_date is not None
                else None
            )
            target, name = operations.select_update_target(
                principal,
                source,
                arguments.recordType,
                arguments.pet_name,
                arguments.target_label,
                original_date,
            )
            changes = arguments.model_dump(
                mode="json",
                exclude={
                    "pet_name",
                    "recordType",
                    "target_label",
                    "target_date",
                    "appointmentDate",
                    "appointmentTime",
                    "appointmentShiftDays",
                    "requested_field",
                },
                exclude_none=True,
            )
            if (
                arguments.appointmentDate is not None
                or arguments.appointmentTime is not None
                or arguments.appointmentShiftDays is not None
            ):
                if not isinstance(target.record, AppointmentRecord):
                    raise ProposalError(ProposalErrorCode.INVALID_RECORD)
                if (
                    arguments.appointmentDate is not None
                    and arguments.appointmentShiftDays is not None
                ):
                    return ToolResult(
                        {}, "¿Quieres indicar una fecha concreta o desplazar la cita?"
                    )
                previous = target.record.scheduled_at.astimezone(_MADRID)
                civil_date = previous.date() + timedelta(days=arguments.appointmentShiftDays or 0)
                changes["scheduledAt"] = _appointment_instant(
                    arguments.appointmentDate or civil_date.isoformat(),
                    arguments.appointmentTime or previous.time().isoformat(),
                    instant,
                )
            if not changes:
                label_field = _REQUIRED[arguments.recordType][0]
                target_label = str(target.record.model_dump(by_alias=True)[label_field])
                follow_up = ToolCall(
                    "propose_health_update",
                    {**arguments.model_dump(exclude_none=True), "target_label": target_label},
                )
                return ToolResult(
                    {},
                    "¿A qué hora quieres mover la cita?"
                    if arguments.requested_field == "appointment_time"
                    and arguments.recordType == "appointment"
                    else f"¿Qué dato quieres cambiar en «{_value(target_label)}»?",
                    history_summary=f"{edit_summary} Falta indicar qué campo quiere cambiar.",
                    pending_follow_up=follow_up,
                    health_flow=HealthFlowContext(
                        arguments.recordType,
                        "supply_time"
                        if arguments.requested_field == "appointment_time"
                        and arguments.recordType == "appointment"
                        else "describe_change",
                    ),
                )
            operation = operations.propose_update(principal, conversation_id, target, name, changes)
        except ValueError:
            return ToolResult({}, "¿Puedes indicar una fecha y hora válidas para el cambio?")
        except ProposalError as error:
            if error.code is ProposalErrorCode.PET_SELECTION_REQUIRED:
                return ToolResult({}, "¿De qué mascota quieres modificar el registro?")
            if error.code in (
                ProposalErrorCode.NOT_FOUND,
                ProposalErrorCode.RECORD_SELECTION_REQUIRED,
            ):
                options = "\n".join(f"- {_value(choice)}" for choice in error.choices)
                return ToolResult(
                    {},
                    (
                        f"¿Cuál quieres modificar?\n\n{options}"
                        if options
                        else "No puedo identificar un único registro. Dime su nombre o motivo "
                        "y la fecha original si hay varios."
                    ),
                    history_summary=f"{edit_summary} Falta identificar el registro original.",
                    pending_follow_up=ToolCall(
                        "propose_health_update",
                        arguments.model_dump(
                            exclude={"target_label", "target_date"}, exclude_none=True
                        ),
                    ),
                    health_flow=HealthFlowContext(
                        arguments.recordType, "select_target", len(error.choices)
                    ),
                )
            if error.code is ProposalErrorCode.INVALID_RECORD:
                return ToolResult({}, "No puedo preparar ese cambio. Revisa los campos indicados.")
            raise ToolExecutionError("Health update could not be prepared") from error
        diff = health_changes(target.record, operation.record)
        before = target.record.model_dump(mode="json", by_alias=True)
        after = operation.record.model_dump(mode="json", by_alias=True)
        lines = [f"### Propuesta de cambio · {_review_text(name)}", ""]
        label_field = _REQUIRED[arguments.recordType][0]
        lines.extend((f"Registro: {_value(before[label_field])}.", ""))
        fields: dict[str, object] = {}
        for field in diff:
            old_value, new_value = before[field], after[field]
            fields[field] = {"before": old_value, "after": new_value}
            if field == "veterinarian":
                for key in _VET_FIELDS:
                    old = (old_value or {}).get(key)
                    new = (new_value or {}).get(key)
                    if old != new:
                        lines.append(
                            f"- {_LABELS[key].capitalize()}: {_value(old)} → {_value(new)}"
                        )
                continue
            if field == "scheduledAt":
                old_value, new_value = (
                    datetime.fromisoformat(value)
                    .astimezone(_MADRID)
                    .strftime("%d/%m/%Y a las %H:%M")
                    for value in (old_value, new_value)
                )
            lines.append(
                f"- {_LABELS[field].capitalize()}: {_value(old_value)} → {_value(new_value)}"
            )
        lines.extend(("", "Revisa los cambios. El registro aún no se ha modificado."))
        return ToolResult(
            {},
            "\n".join(lines),
            history_summary=(
                "Se presentó una propuesta para revisar cambios en "
                f"{label}. Campos revisados: {', '.join(_LABELS[field] for field in diff)}."
            ),
            health_flow=HealthFlowContext(arguments.recordType, "review"),
            proposal=ProposalReview(
                operation.operation_id,
                operation.version,
                operation.expires_at,
                name,
                MappingProxyType(fields),
            ),
        )

    return RegisteredConversationTool(
        "propose_health_update",
        "Prepare edits to an existing health record only when asked. Use target_label and "
        "target_date to identify the original record. Include only fields the user wants changed. "
        "If changing an appointment day or time, preserve the other component by omitting it. "
        "For the day after the stored appointment use appointmentShiftDays=1; do not use tomorrow.",
        HealthUpdateArguments,
        execute,
    )


def _value(value: object) -> str:
    return _review_text(str(value)) if value is not None else "sin dato"
