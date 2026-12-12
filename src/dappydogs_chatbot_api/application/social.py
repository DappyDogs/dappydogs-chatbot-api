import re
import unicodedata

_SPANISH_RESPONSES = {
    "adios": "¡Hasta pronto!",
    "chao": "¡Hasta pronto!",
    "chau": "¡Hasta pronto!",
    "hasta luego": "¡Hasta pronto!",
    "nos vemos": "¡Hasta pronto!",
    "gracias": "¡De nada!",
    "muchas gracias": "¡De nada!",
    "hola": "¡Hola! ¿En qué puedo ayudarte?",
    "buenas": "¡Hola! ¿En qué puedo ayudarte?",
    "como estas": "¡Muy bien, gracias! ¿En qué puedo ayudarte?",
    "que tal estas": "¡Muy bien, gracias! ¿En qué puedo ayudarte?",
}

_ENGLISH_RESPONSES = {
    "goodbye": "See you soon!",
    "bye": "See you soon!",
    "see you": "See you soon!",
    "thanks": "You're welcome!",
    "thank you": "You're welcome!",
    "hello": "Hello! How can I help?",
    "hi": "Hello! How can I help?",
    "how are you": "I'm doing well, thank you! How can I help?",
}

_FAREWELLS = frozenset(
    {"adios", "chao", "chau", "hasta luego", "nos vemos", "goodbye", "bye", "see you"}
)
_THANKS = ("muchas gracias", "gracias", "thank you", "thanks")


def respond_to_social_message(message: str) -> str | None:
    normalized = _normalize(message)
    farewell = _farewell(normalized)
    if farewell is not None:
        return _SPANISH_RESPONSES.get(farewell) or _ENGLISH_RESPONSES.get(farewell)
    return _SPANISH_RESPONSES.get(normalized) or _ENGLISH_RESPONSES.get(normalized)


def should_end_conversation(message: str) -> bool:
    return _farewell(_normalize(message)) is not None


def _farewell(normalized: str) -> str | None:
    normalized = normalized.removeprefix("perfecto ")
    if normalized in _FAREWELLS:
        return normalized
    for thanks in _THANKS:
        for candidate in (
            normalized.removeprefix(thanks + " "),
            normalized.removesuffix(" " + thanks),
        ):
            if candidate in _FAREWELLS:
                return candidate
    return None


def _normalize(message: str) -> str:
    decomposed = unicodedata.normalize("NFKD", message.casefold())
    without_accents = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    words_only = re.sub(r"[^\w\s]", " ", without_accents)
    return " ".join(words_only.split())
