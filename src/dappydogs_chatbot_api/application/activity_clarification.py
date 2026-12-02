import re
import unicodedata

WALK_EXTREME_CLARIFICATION = "¿Quieres saber cuál fue por duración, por distancia o por ambas?"

_WALK_TERMS = frozenset({"paseo", "paseos", "walk", "walks"})
_EXTREME_TERMS = ("mas largo", "mas corto", "longest", "shortest")
_DURATION_TERMS = frozenset(
    {
        "duracion",
        "duro",
        "durar",
        "tiempo",
        "segundo",
        "segundos",
        "minuto",
        "minutos",
        "hora",
        "horas",
        "duration",
        "time",
        "second",
        "seconds",
        "minute",
        "minutes",
        "hour",
        "hours",
    }
)
_DISTANCE_TERMS = frozenset(
    {
        "distancia",
        "metro",
        "metros",
        "kilometro",
        "kilometros",
        "km",
        "distance",
        "meter",
        "meters",
        "metre",
        "metres",
        "kilometer",
        "kilometers",
        "kilometre",
        "kilometres",
    }
)


def clarify_ambiguous_walk_extreme(message: str) -> str | None:
    normalized = _normalize(message)
    words = frozenset(normalized.split())
    is_walk_extreme = bool(words & _WALK_TERMS) and any(
        term in normalized for term in _EXTREME_TERMS
    )
    has_criterion = bool(words & (_DURATION_TERMS | _DISTANCE_TERMS))
    if is_walk_extreme and not has_criterion:
        return WALK_EXTREME_CLARIFICATION
    return None


def _normalize(message: str) -> str:
    decomposed = unicodedata.normalize("NFKD", message.casefold())
    without_accents = "".join(
        character for character in decomposed if not unicodedata.combining(character)
    )
    words_only = re.sub(r"[^\w\s]", " ", without_accents)
    return " ".join(words_only.split())
