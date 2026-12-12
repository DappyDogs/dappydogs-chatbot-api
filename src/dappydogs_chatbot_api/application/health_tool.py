from collections.abc import Callable
from datetime import UTC, datetime, tzinfo
from re import fullmatch, search
from typing import Literal
from unicodedata import normalize

from pydantic import Field

from dappydogs_chatbot_api.application.text import safe_text
from dappydogs_chatbot_api.application.tools import (
    RegisteredTool,
    ToolArguments,
    ToolExecutionError,
    ToolResult,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import HealthFlowContext, ToolCall
from dappydogs_chatbot_api.domain.health import (
    AppointmentRecord,
    DewormingRecord,
    HealthRecord,
    MedicationRecord,
    VaccinationRecord,
    pet_id_from_name,
)
from dappydogs_chatbot_api.ports.health import (
    HealthReadRepository,
    HealthRecordType,
    HealthSourceError,
)
from dappydogs_chatbot_api.ports.pets import RegisteredPetsRepository, RegisteredPetsSourceError

_LABELS: dict[HealthRecordType, str] = {
    "vaccination": "Vacunación",
    "deworming": "Desparasitación",
    "medication": "Medicación",
    "appointment": "Cita veterinaria",
}


def select_explicit_health_query(message: str) -> ToolCall | None:
    normalized = normalize("NFKD", message.casefold()).encode("ascii", "ignore").decode()
    normalized = " ".join(normalized.strip(" ?!.").split())
    if fullmatch(
        r"(?:(?:que|cuales|cuantas|y) )?vacunas?"
        r"(?: (?:tengo|tiene))? registradas?",
        normalized,
    ):
        return ToolCall("query_health_records", {"record_type": "vaccination", "mode": "list"})
    if fullmatch(
        r"(?:(?:que|cuales|cuantas|y) )?(?:medicaciones?|medicamentos?)"
        r"(?: tengo)? registrad[oa]s?",
        normalized,
    ):
        return ToolCall("query_health_records", {"record_type": "medication", "mode": "list"})
    if not fullmatch(
        r"(?:(?:y|tengo|hay|que|cual es|cuando es|dime) )?"
        r"(?:(?:alguna|la|las|mis|mi) )?(?:(?:proxima|proximas) )?"
        r"citas?(?: veterinarias?)?(?: tengo)?(?: (?:proximas?|registradas?))*",
        normalized,
    ):
        return None
    upcoming = bool(search(r"\b(?:proximas?|cuando)\b", normalized))
    return ToolCall(
        "query_health_records",
        {
            "record_type": "appointment",
            "mode": "upcoming" if upcoming else "list",
        },
    )


class HealthQueryArguments(ToolArguments):
    record_type: HealthRecordType
    mode: Literal["list", "upcoming", "scope"]
    limit: int = Field(default=5, strict=True, ge=1, le=10)
    pet_name: str | None = Field(default=None, min_length=1, max_length=120)


def _name_key(name: str | None) -> str | None:
    try:
        return pet_id_from_name(name) if name is not None else None
    except ValueError:
        return None


def _render_record(record: HealthRecord, *, upcoming: bool) -> str:
    if isinstance(record, AppointmentRecord):
        instant = record.scheduled_at.astimezone(UTC)
        return f"{record.subject} · {instant:%d/%m/%Y %H:%M} UTC"
    if isinstance(record, MedicationRecord):
        return f"{record.medication_name} · inicio registrado: {record.start_date:%d/%m/%Y}"
    if isinstance(record, VaccinationRecord):
        name = record.vaccine_name
    else:
        assert isinstance(record, DewormingRecord)
        name = record.product_name
    if upcoming:
        following = record.next_application_date
        if following is None:
            raise ToolExecutionError("Upcoming health record has no next date")
        return f"{name} · próxima aplicación registrada: {following:%d/%m/%Y}"
    return f"{name} · aplicación registrada: {record.application_date:%d/%m/%Y}"


def build_health_query_tool(
    repository: HealthReadRepository,
    pets: RegisteredPetsRepository,
    *,
    now: Callable[[], datetime],
    timezone: tzinfo,
) -> RegisteredTool[HealthQueryArguments]:
    def execute(principal: AuthenticatedPrincipal, arguments: HealthQueryArguments) -> ToolResult:
        try:
            directory = pets.list_for(principal)
        except RegisteredPetsSourceError as error:
            raise ToolExecutionError("Health pet directory could not be read") from error
        if directory.total_count == 0:
            return ToolResult({}, "No hay mascotas vinculadas a los registros de salud.")
        if arguments.pet_name is None:
            matches = directory.pets
            if directory.total_count != 1 or len(matches) != 1:
                return ToolResult({}, "¿De qué mascota quieres consultar los registros?")
        else:
            name_key = _name_key(arguments.pet_name)
            matches = tuple(
                pet for pet in directory.pets if name_key and _name_key(pet.name) == name_key
            )
            if not matches:
                return ToolResult(
                    {}, "No encuentro una mascota con ese nombre en tus registros de salud."
                )
            if len(matches) != 1:
                return ToolResult(
                    {}, "Hay más de una mascota con ese nombre en tus registros de salud."
                )
        pet = matches[0]
        pet_id = _name_key(pet.name)
        if pet_id is None or pet.name is None:
            return ToolResult(
                {}, "Necesito que la mascota tenga un nombre registrado en su perfil."
            )
        pet_name = safe_text(pet.name)
        upcoming = arguments.mode == "upcoming"
        if upcoming and arguments.record_type == "medication":
            return ToolResult({}, "Los registros de medicación no tienen una próxima fecha.")
        lower_bound: str | datetime | None = None
        if upcoming:
            instant = now().astimezone(UTC)
            lower_bound = (
                instant
                if arguments.record_type == "appointment"
                else instant.astimezone(timezone).date().isoformat()
            )
        try:
            page = repository.list_for(
                principal,
                arguments.record_type,
                pet_id=pet_id,
                limit=1 if arguments.mode == "scope" else arguments.limit,
                upcoming_from=lower_bound,
            )
        except HealthSourceError as error:
            raise ToolExecutionError("Health records could not be read") from error
        label = _LABELS[arguments.record_type]
        if not page.records:
            message = (
                f"No hay próximas fechas de {label.lower()} registradas para {pet_name}."
                if upcoming
                else f"No hay registros de {label.lower()} para {pet_name}."
            )
            return ToolResult({}, message)
        if arguments.mode == "scope":
            return ToolResult(
                {},
                f"Los registros consultados corresponden a {pet_name}.",
                history_summary=f"Se aclaró la mascota de los registros de {label.lower()}.",
                pet_name=pet_name,
            )
        lines = [f"### {label} · {pet_name}", ""]
        lines.extend(f"- {_render_record(record, upcoming=upcoming)}" for record in page.records)
        if page.next_cursor is not None and not (upcoming and arguments.limit == 1):
            lines.extend(("", "Hay más registros de este tipo."))
        return ToolResult(
            {},
            "\n".join(lines),
            history_summary=f"Se mostraron registros de {label.lower()} de una mascota autorizada.",
            health_flow=HealthFlowContext(arguments.record_type, "listed"),
            pet_name=pet_name,
        )

    return RegisteredTool(
        "query_health_records",
        "Read recorded vaccinations, deworming, medication or veterinary appointments by type. "
        "Use upcoming for scheduled appointments or next vaccination/deworming dates; "
        "use limit=1 for the next event. Results name the pet linked to the records. "
        "Pass pet_name only when the user has identified the pet by name in context. "
        "Use scope to answer a follow-up that only asks which pet the records are for. "
        "Never use to give medical advice.",
        HealthQueryArguments,
        execute,
    )
