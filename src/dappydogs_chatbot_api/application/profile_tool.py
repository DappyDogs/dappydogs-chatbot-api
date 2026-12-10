import json
from ast import literal_eval
from collections.abc import Mapping
from typing import Any

from pydantic import Field, field_validator

from dappydogs_chatbot_api.application.profile import (
    GetDogProfile,
    ProfileAttribute,
    ProfileCapabilityUnavailableError,
    ProfileQuery,
)
from dappydogs_chatbot_api.application.text import safe_text
from dappydogs_chatbot_api.application.tools import (
    RegisteredTool,
    ToolArguments,
    ToolExecutionError,
    ToolResult,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal

_GENERIC_PET_REFERENCES = frozenset(
    {
        "el perro",
        "la mascota",
        "mi mascota",
        "mi perro",
        "my dog",
        "my pet",
        "the dog",
        "the pet",
    }
)


class DogProfileToolArguments(ToolArguments):
    fields: tuple[ProfileAttribute, ...] = Field(
        min_length=1,
        max_length=len(ProfileAttribute),
        description=(
            "Profile fields requested by the user. Use ['name'] for the pet's name, "
            "['breed'] for breed, ['birth_date'] for birth date, ['gender'] for sex, "
            "['sociability'] for sociability, and ['energy'] for energy. Never send an "
            "empty array."
        ),
        examples=[["name"], ["breed"]],
    )
    pet_name: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        description=(
            "Exact proper name explicitly provided by the user. Omit for generic references."
        ),
    )

    @field_validator("fields", mode="before")
    @classmethod
    def parse_json_encoded_fields(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        normalized = value.strip()
        try:
            decoded = json.loads(normalized)
        except json.JSONDecodeError:
            try:
                decoded = literal_eval(normalized)
            except SyntaxError, ValueError:
                decoded = normalized
        if isinstance(decoded, str):
            return [decoded]
        return decoded

    @field_validator("fields")
    @classmethod
    def validate_unique_fields(
        cls, value: tuple[ProfileAttribute, ...]
    ) -> tuple[ProfileAttribute, ...]:
        if len(value) != len(set(value)):
            raise ValueError("fields must be unique")
        return value

    @field_validator("pet_name")
    @classmethod
    def normalize_pet_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if normalized.casefold() in {"null", "none"}:
            return None
        if not normalized:
            raise ValueError("pet_name cannot be blank")
        if normalized.casefold() in _GENERIC_PET_REFERENCES:
            return None
        return normalized


class DogProfileToolHandler:
    def __init__(self, capability: GetDogProfile) -> None:
        self._capability = capability

    def __call__(
        self,
        principal: AuthenticatedPrincipal,
        arguments: DogProfileToolArguments,
    ) -> ToolResult:
        try:
            payload = self._capability.execute(
                principal,
                ProfileQuery(arguments.fields, pet_name=arguments.pet_name),
            )
        except ProfileCapabilityUnavailableError as error:
            raise ToolExecutionError from error
        pet_name = None
        if arguments.fields == (ProfileAttribute.NAME,) and payload.get("status") == "found":
            raw_name = payload["fields"].get(ProfileAttribute.NAME.value, {})
            value = raw_name.get("value")
            if raw_name.get("status") == "available" and isinstance(value, str):
                pet_name = safe_text(value)
        return ToolResult(
            payload=payload,
            final_response=_render_response(payload, arguments.fields, pet_name=arguments.pet_name),
            pet_name=pet_name,
            pet_name_only=pet_name is not None,
        )


def build_dog_profile_tool(capability: GetDogProfile) -> RegisteredTool[DogProfileToolArguments]:
    return RegisteredTool(
        name="get_dog_profile",
        description=(
            "Return only the requested dog profile fields for the authenticated user. "
            "Only when the user provides a proper pet name, pass that exact name in "
            "pet_name. Generic references such as 'my dog', 'my pet', 'mi perro', or "
            "'mi mascota' are not names, so omit pet_name for them. "
            "A catalogue field with value_type catalog_code is available and its numeric "
            "value must be reported exactly without qualifying it as missing or unregistered."
        ),
        arguments_type=DogProfileToolArguments,
        handler=DogProfileToolHandler(capability),
    )


def _render_response(
    payload: Mapping[str, Any],
    fields: tuple[ProfileAttribute, ...],
    *,
    pet_name: str | None,
) -> str:
    if payload.get("status") == "not_found":
        if pet_name is not None:
            return f"No hay una mascota registrada con el nombre {safe_text(pet_name)}."
        return "No hay un perfil de perro registrado para tu cuenta."
    raw_fields = payload.get("fields")
    if not isinstance(raw_fields, Mapping):
        raise ToolExecutionError
    if len(fields) > 1:
        return _render_profile_table(raw_fields, fields, pet_name=pet_name)
    sentences = [_render_field(field, raw_fields.get(field.value)) for field in fields]
    return " ".join(sentences)


def _render_profile_table(
    raw_fields: Mapping[str, object],
    fields: tuple[ProfileAttribute, ...],
    *,
    pet_name: str | None,
) -> str:
    title_name = pet_name
    raw_name = raw_fields.get(ProfileAttribute.NAME.value)
    if isinstance(raw_name, Mapping) and raw_name.get("status") == "available":
        value = raw_name.get("value")
        if isinstance(value, str):
            title_name = value
    title = f"Perfil de {_markdown_text(title_name)}" if title_name else "Perfil de la mascota"
    rows = [
        f"| {_profile_field_label(field)} | "
        f"{_profile_table_value(field, raw_fields.get(field.value))} |"
        for field in fields
    ]
    return "\n".join((f"### {title}", "", "| Dato | Valor |", "|---|---|", *rows))


def _profile_field_label(field: ProfileAttribute) -> str:
    return {
        ProfileAttribute.NAME: "Nombre",
        ProfileAttribute.BIRTH_DATE: "Fecha de nacimiento",
        ProfileAttribute.BREED: "Raza",
        ProfileAttribute.GENDER: "Sexo",
        ProfileAttribute.SOCIABILITY: "Sociabilidad",
        ProfileAttribute.ENERGY: "Energía",
    }[field]


def _profile_table_value(field: ProfileAttribute, raw_value: object) -> str:
    if not isinstance(raw_value, Mapping):
        raise ToolExecutionError
    if raw_value.get("status") == "unavailable":
        return "No registrado"
    value = raw_value.get("value")
    if field is ProfileAttribute.NAME and isinstance(value, str):
        return _markdown_text(value)
    if field is ProfileAttribute.BIRTH_DATE and isinstance(value, str):
        return value[:4] if raw_value.get("precision") == "year" else value
    if raw_value.get("value_type") == "catalog_code" and isinstance(value, int):
        return f"Código {value}"
    if raw_value.get("value_type") == "catalog_label" and isinstance(value, str):
        return _markdown_text(value)
    raise ToolExecutionError


def _markdown_text(value: str) -> str:
    return safe_text(value).replace("|", "\\|")


def _render_field(field: ProfileAttribute, raw_value: object) -> str:
    if not isinstance(raw_value, Mapping):
        raise ToolExecutionError
    value = raw_value.get("value")
    if raw_value.get("status") == "unavailable":
        return {
            ProfileAttribute.NAME: "El nombre de tu perro no está registrado.",
            ProfileAttribute.BIRTH_DATE: "La fecha de nacimiento de tu perro no está registrada.",
            ProfileAttribute.BREED: "La raza de tu perro no está registrada.",
            ProfileAttribute.GENDER: "El sexo de tu perro no está registrado.",
            ProfileAttribute.SOCIABILITY: "La sociabilidad de tu perro no está registrada.",
            ProfileAttribute.ENERGY: "El nivel de energía de tu perro no está registrado.",
        }[field]
    if field is ProfileAttribute.NAME and isinstance(value, str):
        return f"Tu perro se llama {safe_text(value)}."
    if field is ProfileAttribute.BIRTH_DATE and isinstance(value, str):
        if raw_value.get("precision") == "year":
            return f"El año de nacimiento registrado de tu perro es {value[:4]}."
        return f"La fecha de nacimiento registrada de tu perro es {value}."
    if raw_value.get("value_type") == "catalog_code" and isinstance(value, int):
        sentence_start = {
            ProfileAttribute.BREED: "La raza de tu perro está registrada",
            ProfileAttribute.GENDER: "El sexo de tu perro está registrado",
            ProfileAttribute.SOCIABILITY: "La sociabilidad de tu perro está registrada",
            ProfileAttribute.ENERGY: "El nivel de energía de tu perro está registrado",
        }.get(field)
        if sentence_start is not None:
            return f"{sentence_start} con el código {value}."
    if raw_value.get("value_type") == "catalog_label" and isinstance(value, str):
        subject = {
            ProfileAttribute.BREED: "La raza de tu perro",
            ProfileAttribute.GENDER: "El sexo de tu perro",
            ProfileAttribute.SOCIABILITY: "La sociabilidad de tu perro",
            ProfileAttribute.ENERGY: "El nivel de energía de tu perro",
        }.get(field)
        if subject is not None:
            return f"{subject} es {safe_text(value)}."
    raise ToolExecutionError
