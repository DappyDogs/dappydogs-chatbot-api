from pathlib import Path
from unittest.mock import Mock

from dappydogs_chatbot_api.application.conversation import ConversationTurn
from dappydogs_chatbot_api.application.pending_health import PendingHealthOperations, ProposalState
from dappydogs_chatbot_api.chat import build_chat_orchestrator
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import ModelResponse, ToolCall
from dappydogs_chatbot_api.domain.pets import RegisteredPet, RegisteredPetsDirectory
from dappydogs_chatbot_api.settings import Settings


def test_chat_requests_missing_fields_and_exposes_a_validated_pending_proposal(monkeypatch):
    provider = Mock()
    proposal_fields = {
        "recordType": "appointment",
        "pet_name": "Dappy",
        "subject": "Revisión ficticia",
    }
    provider.complete.side_effect = [
        ModelResponse(tool_calls=(ToolCall("propose_health_record", proposal_fields),)),
        ModelResponse(
            tool_calls=(
                ToolCall(
                    "propose_health_record",
                    {**proposal_fields, "appointmentDate": "2026-12-11"},
                ),
            )
        ),
        ModelResponse(
            tool_calls=(
                ToolCall(
                    "propose_health_record",
                    {
                        **proposal_fields,
                        "appointmentDate": "2026-12-11",
                        "appointmentTime": "12:00",
                    },
                ),
            )
        ),
    ]
    monkeypatch.setattr("dappydogs_chatbot_api.chat._build_model_provider", lambda _: provider)
    pets = Mock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet("primary", "Dappy"),))
    operations = PendingHealthOperations(pets)
    orchestrator, _ = build_chat_orchestrator(
        Settings(_env_file=None), Path("tests/fixtures/users"), pending_health=operations
    )
    principal = AuthenticatedPrincipal(uid="verified-user", app_id="test")
    session = "proposal-test"
    first = orchestrator.execute(
        principal, ConversationTurn(session, "Quiero registrar una revisión para Dappy.")
    )
    assert first.content == "¿Para qué día y hora sería la cita?"
    assert first.proposals == ()
    pets.list_for.assert_not_called()
    second = orchestrator.execute(
        principal, ConversationTurn(session, "El 11 de diciembre de 2026.")
    )
    assert second.content == "¿A qué hora sería?"
    assert second.proposals == ()
    third = orchestrator.execute(principal, ConversationTurn(session, "A las 12:00."))
    (review,) = third.proposals
    assert "aún no se ha guardado" in third.content
    assert "11/12/2026 a las 12:00" in third.content
    assert review.pet_name == "Dappy"
    assert review.version == 1
    assert review.fields["scheduledAt"] == "2026-12-11T11:00:00Z"
    assert operations.get(principal, session, review.operation_id).state is ProposalState.PENDING
    assert review.operation_id not in third.content
    assert "ownerUid" not in review.fields
    approval = orchestrator.execute(principal, ConversationTurn(session, "¡Son correctos!"))
    assert "aún no puede guardarlos" in approval.content
    assert approval.proposals == ()
    assert provider.complete.call_count == 3
    assert operations.get(principal, session, review.operation_id).version == review.version


def test_short_date_answer_completes_pending_appointment_without_model(monkeypatch):
    provider = Mock()
    provider.complete.side_effect = [
        ModelResponse(
            tool_calls=(
                ToolCall(
                    "propose_health_record",
                    {
                        "recordType": "appointment",
                        "subject": "Revisión ficticia",
                        "appointmentTime": "12:30",
                    },
                ),
            )
        )
    ]
    monkeypatch.setattr("dappydogs_chatbot_api.chat._build_model_provider", lambda _: provider)
    pets = Mock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet("primary", "Dappy"),))
    orchestrator, _ = build_chat_orchestrator(
        Settings(_env_file=None),
        Path("tests/fixtures/users"),
        pending_health=PendingHealthOperations(pets),
    )
    principal = AuthenticatedPrincipal(uid="verified-user", app_id="test")
    first = orchestrator.execute(
        principal, ConversationTurn("test-date", "Apunta una revisión a las 12:30.")
    )
    assert first.content == "¿Qué día sería la cita?"
    second = orchestrator.execute(principal, ConversationTurn("test-date", "El 13/12/26"))
    (review,) = second.proposals
    assert review.fields["scheduledAt"] == "2026-12-13T11:30:00Z"
    assert "13/12/2026 a las 12:30" in second.content
    provider.complete.assert_called_once()
