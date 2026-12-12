import pytest

from dappydogs_chatbot_api.application.clarification_tool import build_clarification_tool
from dappydogs_chatbot_api.application.tools import InvalidToolArgumentsError, ToolRegistry
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import ToolCall


def test_clarification_tool_asks_only_a_supported_friendly_question() -> None:
    registry = ToolRegistry("test", (build_clarification_tool(),))
    call = registry.prepare(ToolCall("ask_clarification", {"detail": "activity_period"}))
    result = registry.execute(AuthenticatedPrincipal(uid="test-user", app_id="test"), call)
    assert result.final_response == "¿Te refieres a esta semana, la pasada, este mes o el anterior?"
    assert call.context_hint == "ask_clarification (detail=activity_period)"

    with pytest.raises(InvalidToolArgumentsError):
        registry.prepare(
            ToolCall("ask_clarification", {"detail": "activity_period", "text": "Arbitrary prompt"})
        )
