import pytest

from dappydogs_chatbot_api.application.activity_clarification import (
    WALK_EXTREME_CLARIFICATION,
    clarify_ambiguous_walk_extreme,
)


@pytest.mark.parametrize(
    "message",
    [
        "¿Cuál ha sido mi paseo más largo?",
        "¿Cuál ha sido mi paseo más largo hasta ahora?",
        "¿Cuál fue el paseo más corto del mes pasado?",
        "What was my longest walk?",
    ],
)
def test_ambiguous_walk_extreme_requests_clarification(message: str) -> None:
    assert clarify_ambiguous_walk_extreme(message) == WALK_EXTREME_CLARIFICATION


@pytest.mark.parametrize(
    "message",
    [
        "¿Cuál fue mi paseo de mayor distancia?",
        "¿Cuál fue el paseo que más duró?",
        "¿Cuál fue mi paseo más largo en kilómetros?",
        "¿Cuál fue mi paseo más corto en minutos?",
        "¿Cuánto duró mi último paseo?",
        "¿Cuántos paseos di este mes?",
    ],
)
def test_explicit_or_unrelated_requests_do_not_request_clarification(message: str) -> None:
    assert clarify_ambiguous_walk_extreme(message) is None
