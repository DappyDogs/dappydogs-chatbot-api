import pytest

from dappydogs_chatbot_api.application.social import (
    respond_to_social_message,
    should_end_conversation,
)


@pytest.mark.parametrize(
    ("message", "expected"),
    [
        ("adiós!", "¡Hasta pronto!"),
        ("  HASTA LUEGO... ", "¡Hasta pronto!"),
        ("muchas gracias", "¡De nada!"),
        ("hola", "¡Hola! ¿En qué puedo ayudarte?"),
        ("¿Qué tal estás?", "¡Muy bien, gracias! ¿En qué puedo ayudarte?"),
        ("bye!", "See you soon!"),
        ("Gracias, ¡hasta luego!", "¡Hasta pronto!"),
        ("Chao!", "¡Hasta pronto!"),
        ("Perfecto, gracias! chao", "¡Hasta pronto!"),
    ],
)
def test_social_messages_receive_deterministic_responses(message: str, expected: str) -> None:
    assert respond_to_social_message(message) == expected


@pytest.mark.parametrize(
    "message",
    [
        "adiós, pero antes dime cómo se llama mi perro",
        "hola, ¿cuántas mascotas tengo?",
        "gracias por decirme qué raza tiene",
        "gracias, hasta luego, pero dime antes qué citas tengo",
    ],
)
def test_messages_with_product_questions_are_not_intercepted(message: str) -> None:
    assert respond_to_social_message(message) is None
    assert not should_end_conversation(message)


@pytest.mark.parametrize(
    "message",
    [
        "adiós!",
        "hasta luego",
        "bye",
        "see you",
        "Gracias, ¡hasta luego!",
        "Bye, thanks!",
        "Chao!",
        "Chau",
    ],
)
def test_farewells_end_the_conversation(message: str) -> None:
    assert should_end_conversation(message)
