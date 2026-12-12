from typing import Literal

from dappydogs_chatbot_api.application.tools import RegisteredTool, ToolArguments, ToolResult
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal

type ClarificationDetail = Literal[
    "pet",
    "profile_fact",
    "activity_period",
    "walk_criterion",
    "health_category",
    "health_record",
    "health_change",
]

_QUESTIONS: dict[ClarificationDetail, str] = {
    "pet": "¿De qué mascota quieres que miremos los datos?",
    "profile_fact": "¿Qué te gustaría saber de tu mascota?",
    "activity_period": "¿Te refieres a esta semana, la pasada, este mes o el anterior?",
    "walk_criterion": "¿Quieres que miremos el paseo por duración, por distancia o por ambas?",
    "health_category": "¿Quieres consultar vacunas, desparasitaciones, medicación o citas?",
    "health_record": "¿Qué registro quieres revisar? Puedes indicarme el nombre y la fecha.",
    "health_change": "¿Qué dato quieres cambiar?",
}


class ClarificationArguments(ToolArguments):
    detail: ClarificationDetail


def build_clarification_tool() -> RegisteredTool[ClarificationArguments]:
    def execute(
        _principal: AuthenticatedPrincipal, arguments: ClarificationArguments
    ) -> ToolResult:
        return ToolResult({}, _QUESTIONS[arguments.detail])

    return RegisteredTool(
        "ask_clarification",
        "Ask one focused question when a supported request is missing a necessary detail. "
        "Do not use it for an unsupported request or when the detail is known from context.",
        ClarificationArguments,
        execute,
    )
