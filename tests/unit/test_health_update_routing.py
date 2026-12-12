from dappydogs_chatbot_api.application.health_proposal_tool import (
    ground_health_update,
    is_health_only_query,
)
from dappydogs_chatbot_api.application.pending_health import acknowledges_proposal
from dappydogs_chatbot_api.domain.conversation import ToolCall


def test_vaccine_selector_is_normalized_and_cannot_reuse_an_old_target() -> None:
    call = ToolCall(
        "propose_health_update",
        {"recordType": "vaccination", "target_label": "la vacuna Polivalente"},
    )
    named = ground_health_update(call, "Quiero modificar la vacuna polivalente.", None)
    assert named.arguments["target_label"] == "Polivalente"
    unnamed = ground_health_update(call, "Quiero modificar una vacina.", named)
    assert "target_label" not in unnamed.arguments
    correction = ground_health_update(
        call, "No he dicho Polivalente, quiero modificar la otra.", named
    )
    assert "target_label" not in correction.arguments


def test_appointment_field_follow_up_keeps_target_and_asks_for_time() -> None:
    pending = ToolCall(
        "propose_health_update",
        {"recordType": "appointment", "target_label": "Seguimiento"},
    )
    call = ToolCall("propose_health_update", {"recordType": "appointment"})
    field = ground_health_update(call, "La hora", pending)
    assert field.arguments["requested_field"] == "appointment_time"
    assert field.arguments["target_label"] == "Seguimiento"
    time = ground_health_update(call, "La hora, a las 14:56", pending)
    assert time.arguments["appointmentTime"] == "14:56"
    assert time.arguments["target_label"] == "Seguimiento"
    spoken = ground_health_update(
        call,
        "Solo la hora, que sea sobre las cuatro y media de la tarde.",
        pending,
    )
    assert spoken.arguments["appointmentTime"] == "16:30"
    assert spoken.arguments["target_label"] == "Seguimiento"


def test_selects_an_appointment_from_a_natural_option_reference() -> None:
    call = ToolCall("propose_health_update", {"recordType": "appointment"})
    selection = ground_health_update(call, "La de Revisión anterior", call)
    assert selection.arguments["target_label"] == "Revisión anterior"
    vaccine = ToolCall("propose_health_update", {"recordType": "vaccination"})
    assert (
        ground_health_update(vaccine, "La Polivalente.", vaccine).arguments["target_label"]
        == "Polivalente"
    )


def test_health_only_routing_preserves_a_requested_walk() -> None:
    assert is_health_only_query("¿Qué citas y vacunas tengo registradas para mi mascota?")
    assert not is_health_only_query("¿Qué vacunas tengo y cuánto duró mi último paseo?")


def test_proposal_confirmation_distinguishes_approval_from_a_question_or_edit() -> None:
    assert acknowledges_proposal("Los datos están bien.")
    assert acknowledges_proposal("Sí, guárdalo.")
    assert not acknowledges_proposal("¿Los datos están bien?")
    assert not acknowledges_proposal("Sí, pero cambia la hora.")
