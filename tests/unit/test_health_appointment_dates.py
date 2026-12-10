from datetime import date

import pytest

from dappydogs_chatbot_api.application.health_proposal_tool import (
    _civil_appointment_date,
    continue_appointment_date,
)
from dappydogs_chatbot_api.domain.conversation import ToolCall


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("13/12", date(2026, 12, 13)),
        ("el 13/12/26", date(2026, 12, 13)),
        ("13/12/2026", date(2026, 12, 13)),
        ("1/9", date(2026, 9, 1)),
        ("01/09", date(2026, 9, 1)),
        ("el día 01/09 del año que viene", date(2027, 9, 1)),
        ("1/9 del próximo año", date(2027, 9, 1)),
        ("El domingo que viene", date(2026, 12, 13)),
        ("pasado pasado mañana", date(2026, 12, 13)),
    ],
)
def test_appointment_date_resolves_in_spanish(text: str, expected: date) -> None:
    assert _civil_appointment_date(text, date(2026, 12, 10)) == expected


@pytest.mark.parametrize("text", ["01/099", "31/02", "29/02/26", "1/9/2026 del año que viene"])
def test_invalid_appointment_date_is_not_guessed(text: str) -> None:
    with pytest.raises(ValueError):
        _civil_appointment_date(text, date(2026, 12, 10))


def test_date_follow_up_keeps_known_fields_and_only_uses_pending_context() -> None:
    pending = ToolCall(
        "propose_health_record",
        {"recordType": "appointment", "subject": "Revisión ficticia", "appointmentTime": "12:30"},
    )
    assert continue_appointment_date("el domingo que viene", None) is None
    assert continue_appointment_date("¿Qué vacunas tengo?", pending) is None
    continued = continue_appointment_date("el 13/12", pending)
    assert continued is not None
    assert continued.arguments == {**pending.arguments, "appointmentDate": "el 13/12"}
    next_year = continue_appointment_date("el día 01/09 del año que viene", pending)
    assert next_year is not None
    assert next_year.arguments == {
        **pending.arguments,
        "appointmentDate": "el dia 01/09 del ano que viene",
    }
