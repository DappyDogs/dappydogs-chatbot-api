from argparse import Namespace
from pathlib import Path
from unittest.mock import Mock

import pytest

from dappydogs_chatbot_api.adapters.openai import OpenAIModelProvider
from dappydogs_chatbot_api.application.conversation import (
    ConversationOrchestrator,
    ConversationProviderUnavailableError,
    ConversationQuotaExceededError,
)
from dappydogs_chatbot_api.chat import (
    SYSTEM_INSTRUCTION,
    _build_model_provider,
    _run_turn,
    main,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.settings import Settings


def test_system_instruction_supports_both_walk_extreme_criteria() -> None:
    normalized_instruction = " ".join(SYSTEM_INSTRUCTION.split())

    assert "duration, distance, or both" in normalized_instruction
    assert "call get_walk_record twice" in normalized_instruction


def test_chat_builds_openai_provider_from_typed_settings() -> None:
    provider = _build_model_provider(
        Settings(
            _env_file=None,
            model_base_url="https://api.openai.com/v1",
            model_name="gpt-6-luna",
            openai_api_key="test-key",
        )
    )

    assert isinstance(provider, OpenAIModelProvider)
    provider.close()


def test_chat_rejects_openai_provider_without_api_key() -> None:
    with pytest.raises(ValueError, match="OPENAI_API_KEY"):
        _build_model_provider(
            Settings(
                _env_file=None,
                model_base_url="https://api.openai.com/v1",
                model_name="gpt-6-luna",
            )
        )


def test_chat_returns_a_safe_message_when_openai_is_unavailable(
    capsys: pytest.CaptureFixture[str],
) -> None:
    orchestrator = Mock(spec=ConversationOrchestrator)
    orchestrator.execute.side_effect = ConversationProviderUnavailableError

    outcome = _run_turn(
        orchestrator,
        AuthenticatedPrincipal(uid="verified-user", app_id="verified-app"),
        "conversation-1",
        "¿Cuántos paseos he dado este mes?",
    )

    assert outcome == 1
    assert capsys.readouterr().out.strip() == (
        "¡Vaya! Ahora mismo no puedo responderte. Inténtalo de nuevo dentro de unos minutos, "
        "por favor."
    )


def test_interactive_chat_exits_at_quota(monkeypatch, capsys) -> None:
    orchestrator = Mock(spec=ConversationOrchestrator)
    orchestrator.execute.side_effect = ConversationQuotaExceededError
    provider = Mock()
    prompt = Mock(return_value="¿Cuántos paseos he dado?")
    monkeypatch.setattr("builtins.input", prompt)
    monkeypatch.setattr(
        "dappydogs_chatbot_api.chat.parse_args",
        lambda: Namespace(
            user_id="verified-user",
            users_directory=Path("."),
            question=None,
            emulator_metrics=False,
        ),
    )
    monkeypatch.setattr(
        "dappydogs_chatbot_api.chat._build_activity_runtime", lambda _: (None, None, None)
    )
    monkeypatch.setattr(
        "dappydogs_chatbot_api.chat.build_chat_orchestrator",
        lambda *args, **kwargs: (orchestrator, provider),
    )
    assert main() == 0
    prompt.assert_called_once()
    provider.close.assert_called_once()
    assert "Has alcanzado el límite diario" in capsys.readouterr().out
