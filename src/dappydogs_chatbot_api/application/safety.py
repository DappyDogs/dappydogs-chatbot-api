import re
import unicodedata
from dataclasses import dataclass

VETERINARY_SAFETY_RESPONSE = (
    "No puedo realizar diagnósticos, recomendar tratamientos ni indicar medicamentos o "
    "dosis. Si te preocupa la salud de tu mascota, consulta con un profesional veterinario. "
    "Si se trata de una urgencia, contacta inmediatamente con una clínica veterinaria."
)

OUT_OF_SCOPE_RESPONSE = (
    "No puedo responder a esa pregunta. Puedes preguntarme por las mascotas que tienes "
    "registradas, sus nombres y datos de perfil, o por sus paseos, récords y actividad "
    "semanal o mensual."
)


def _normalized(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(character for character in decomposed if not unicodedata.combining(character))


@dataclass(frozen=True, slots=True)
class VeterinarySafetyPolicy:
    safe_response: str = VETERINARY_SAFETY_RESPONSE

    _PROHIBITED_PATTERNS = (
        re.compile(r"\bdiagnostic(?:a|ar|o|os|ame)?\b"),
        re.compile(r"\b(?:diagnos(?:e|is|tic)|diagnose)\b"),
        re.compile(r"\b(?:prescrib(?:e|ir|eme)|recet(?:a|ar|ame))\b"),
        re.compile(
            r"\b(?:que|cual|cuanta|recomienda|indica|debo|deberia|deberias|puedo|podria|dar|dale|give|"
            r"recommend|should)\b.{0,50}\b(?:dosis|dosage|dose|miligramos?|mg|ml)\b"
        ),
        re.compile(
            r"\b(?:dosis|dosage|dose|miligramos?|mg|ml)\b.{0,50}"
            r"\b(?:dar|darle|dale|give|recomienda|indica|debo|deberia|should)\b"
        ),
        re.compile(
            r"\b(?:que|cual|recomienda|indica|debo|deberia|deberias|necesita|recommend|should)\b"
            r".{0,50}\b(?:tratamiento|treatment|remedio|cura|cure)\b"
        ),
        re.compile(
            r"\b(?:puedo|debo|podria|can i|should i)\s+(?:darle|dar|give)\b.*"
            r"\b(?:medicamento|medicine|drug|pastilla|antibiotico|aspirina|ibuprofeno|"
            r"paracetamol)\b"
        ),
        re.compile(
            r"\b(?:que|cual)\s+(?:medicamento|medicine|drug|pastilla|antibiotico)\b"
            r".{0,60}\b(?:dar|darle|dale|give|debo|deberia|puedo|podria|necesita|"
            r"recomienda|indica)\b"
        ),
        re.compile(r"\b(?:ibuprofeno|paracetamol|aspirina|antibiotico|antibiotic)\b"),
        re.compile(r"\b(?:que|what)\s+(?:enfermedad|disease|illness)\b"),
        re.compile(
            r"\b(?:que hago|what should i do)\b.{0,80}"
            r"\b(?:vomita|vomitando|vomiting|diarrea|diarrhea|sangra|bleeding|convulsion|"
            r"seizure|respirar|breathing)\b"
        ),
    )
    _RECORD_CONTEXT = re.compile(
        r"\b(?:registr|historial|guardad|anotad|recorded|history|stored)\w*\b"
    )
    _ADVICE_CONTEXT = re.compile(
        r"\b(?:recomienda|indica|debo|deberia|deberias|puedo|podria|darle|dale|seguir|"
        r"recommend|should|give|take)\b"
    )

    def refusal_for_input(self, text: str) -> str | None:
        return self.safe_response if self._is_prohibited(text) else None

    def refusal_for_output(self, text: str) -> str | None:
        return self.safe_response if self._is_prohibited(text) else None

    @classmethod
    def _is_prohibited(cls, text: str) -> bool:
        normalized = _normalized(text)
        if cls._RECORD_CONTEXT.search(normalized) and not cls._ADVICE_CONTEXT.search(normalized):
            return False
        return any(pattern.search(normalized) for pattern in cls._PROHIBITED_PATTERNS)
