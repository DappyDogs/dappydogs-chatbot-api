from datetime import UTC, datetime
from unittest.mock import Mock

from dappydogs_chatbot_api.application.clarification_tool import build_clarification_tool
from dappydogs_chatbot_api.application.conversation import (
    ConversationOrchestrator,
    ConversationTurn,
    InMemoryConversationStore,
)
from dappydogs_chatbot_api.application.health_proposal_tool import build_health_update_tool
from dappydogs_chatbot_api.application.pending_health import (
    HealthUpdateTarget,
    PendingHealthOperations,
    ProposalError,
    ProposalErrorCode,
)
from dappydogs_chatbot_api.application.tools import RegisteredTool, ToolArguments, ToolRegistry
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import (
    ConversationMessage,
    MessageRole,
    ModelResponse,
    ToolCall,
)
from dappydogs_chatbot_api.domain.health import validate_health_record
from dappydogs_chatbot_api.domain.pets import RegisteredPet, RegisteredPetsDirectory


def test_appointment_edit_retains_topic_and_moves_relative_to_existing_day() -> None:
    principal = AuthenticatedPrincipal(uid="verified-user", app_id="test")
    now = datetime(2026, 12, 10, 10, tzinfo=UTC)
    original = validate_health_record(
        {
            "recordType": "appointment",
            "recordId": "fixture-review",
            "ownerUid": principal.uid,
            "petId": "dappy",
            "schemaVersion": 2,
            "origin": "system",
            "idempotencyKey": "fixture-appointment-1",
            "createdAt": now,
            "updatedAt": now,
            "scheduledAt": datetime(2026, 12, 15, 11, 46, tzinfo=UTC),
            "subject": "Revisión anual",
        }
    )
    pets = Mock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet("primary", "Dappy"),))
    source = Mock()
    source.find_target.side_effect = [
        ProposalError(ProposalErrorCode.RECORD_SELECTION_REQUIRED),
        HealthUpdateTarget(original, now),
        HealthUpdateTarget(original, now),
    ]
    provider = Mock()
    provider.complete.side_effect = [
        ModelResponse(tool_calls=(ToolCall("ask_clarification", {"detail": "health_record"}),)),
        ModelResponse(
            tool_calls=(
                ToolCall(
                    "propose_health_update",
                    {
                        "recordType": "appointment",
                        "target_label": "Revisión anual",
                        "appointmentShiftDays": 1,
                    },
                ),
            )
        ),
        ModelResponse(
            tool_calls=(
                ToolCall(
                    "propose_health_update",
                    {"recordType": "appointment", "target_label": "Seguimiento"},
                ),
            )
        ),
    ]
    store = InMemoryConversationStore()
    store.save(
        principal,
        "test",
        (
            ConversationMessage(
                MessageRole.ASSISTANT, "Se mostraron registros de cita veterinaria."
            ),
        ),
    )
    operations = PendingHealthOperations(pets, clock=lambda: now)
    tool = build_health_update_tool(operations, source, now=lambda: now)
    confirmer = Mock()
    chat = ConversationOrchestrator(
        provider,
        ToolRegistry(
            "test",
            (
                tool,
                build_clarification_tool(),
                RegisteredTool(
                    "get_dog_profile",
                    "Read profile.",
                    ToolArguments,
                    lambda *_: {},
                ),
            ),
        ),
        store,
        system_instruction="Use closed tools.",
        allow_direct_model_responses=False,
        health_confirmer=confirmer,
    )
    first = chat.execute(principal, ConversationTurn("test", "Me gustaría modificar una de ellas"))
    assert "identificar un único registro" in first.content
    result = chat.execute(
        principal,
        ConversationTurn(
            "test", "Quiero modificar la Revisión anual para el día siguiente a la misma hora"
        ),
    )
    (proposal,) = result.proposals
    assert proposal.fields["scheduledAt"] == {
        "before": "2026-12-15T11:46:00Z",
        "after": "2026-12-16T11:46:00Z",
    }
    assert "¿Quieres guardar esta propuesta?" in result.content
    confirmer.confirm.return_value.replayed = False
    approval = chat.execute(principal, ConversationTurn("test", "Los datos están bien"))
    assert approval.content == "He guardado el registro."
    confirmer.confirm.assert_called_once()
    assert confirmer.confirm.call_args.args[1].operation_id == proposal.operation_id
    assert confirmer.confirm.call_args.args[1].version == proposal.version
    assert provider.complete.call_count == 2
    third = chat.execute(
        principal, ConversationTurn("test", "Quiero modificar la cita de seguimiento")
    )
    assert "¿Qué dato quieres cambiar" in third.content
    assert not third.proposals
    second_messages, second_tools = provider.complete.call_args_list[1].args
    assert any("stage=select_target" in message.content for message in second_messages)
    assert {tool.name for tool in second_tools} == {
        "propose_health_update",
        "get_dog_profile",
        "ask_clarification",
    }
    assert all(message.pending_follow_up is None for message in second_messages)
    assert all(not message.proposal_refs for message in second_messages)

    provider.complete.side_effect = None
    provider.complete.return_value = ModelResponse(content="Cambiaste la fecha de la cita.")
    recall = chat.execute(
        principal, ConversationTurn("test", "¿Qué habíamos cambiado antes en la cita?")
    )
    assert recall.content == "Cambiaste la fecha de la cita."
    messages, tools = provider.complete.call_args.args
    assert tools == ()
    assert any("Resumen del cambio confirmado" in message.content for message in messages)
    assert all(not message.proposal_refs and message.review_summary is None for message in messages)
    assert source.find_target.call_count == 3
    confirmer.confirm.assert_called_once()
