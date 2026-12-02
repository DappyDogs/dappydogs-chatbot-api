import json

import httpx
import pytest

from dappydogs_chatbot_api.adapters.openai import OpenAIModelProvider
from dappydogs_chatbot_api.domain.conversation import (
    ConversationMessage,
    MessageRole,
    ToolCall,
)
from dappydogs_chatbot_api.ports.model import ModelProviderError, ModelTool


def test_openai_provider_sends_responses_contract_and_parses_tool_call() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.openai.com/v1/responses"
        assert request.headers["authorization"] == "Bearer test-key"
        payload = json.loads(request.content)
        assert payload["model"] == "gpt-6-luna"
        assert payload["max_output_tokens"] == 1024
        assert payload["store"] is False
        assert payload["input"] == [
            {"role": "system", "content": "Use registered tools."},
            {"role": "user", "content": "¿Cómo se llama?"},
        ]
        assert payload["tools"] == [
            {
                "type": "function",
                "name": "get_dog_name",
                "description": "Return the name",
                "parameters": {"type": "object", "additionalProperties": False},
                "strict": False,
            }
        ]
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "call_profile_1",
                        "name": "get_dog_name",
                        "arguments": "{}",
                    }
                ],
                "usage": {"input_tokens": 21, "output_tokens": 5},
            },
        )

    provider = OpenAIModelProvider(
        api_key="test-key",
        base_url="https://api.openai.com/v1",
        model="gpt-6-luna",
        timeout_seconds=10,
        max_output_tokens=1024,
        transport=httpx.MockTransport(respond),
    )

    response = provider.complete(
        (
            ConversationMessage(MessageRole.SYSTEM, "Use registered tools."),
            ConversationMessage(MessageRole.USER, "¿Cómo se llama?"),
        ),
        (
            ModelTool(
                "get_dog_name",
                "Return the name",
                {"type": "object", "additionalProperties": False},
            ),
        ),
    )

    assert response.tool_calls == (ToolCall("get_dog_name", {}, "call_profile_1"),)
    assert response.usage.prompt_tokens == 21
    assert response.usage.completion_tokens == 5
    provider.close()


def test_openai_provider_correlates_function_output_in_a_follow_up_request() -> None:
    def respond(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content)
        assert payload["input"] == [
            {"role": "user", "content": "¿Cómo se llama?"},
            {
                "type": "function_call",
                "call_id": "call_profile_1",
                "name": "get_dog_name",
                "arguments": "{}",
            },
            {
                "type": "function_call_output",
                "call_id": "call_profile_1",
                "output": '{"name":"Dappy"}',
            },
        ]
        return httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "role": "assistant",
                        "content": [{"type": "output_text", "text": "Se llama Dappy."}],
                    }
                ]
            },
        )

    provider = OpenAIModelProvider(
        api_key="test-key",
        base_url="https://api.openai.com/v1",
        model="gpt-6-luna",
        timeout_seconds=10,
        max_output_tokens=1024,
        transport=httpx.MockTransport(respond),
    )

    response = provider.complete(
        (
            ConversationMessage(MessageRole.USER, "¿Cómo se llama?"),
            ConversationMessage(
                MessageRole.ASSISTANT,
                "",
                tool_calls=(ToolCall("get_dog_name", {}, "call_profile_1"),),
            ),
            ConversationMessage(MessageRole.TOOL, '{"name":"Dappy"}', "get_dog_name"),
        ),
        (),
    )

    assert response.content == "Se llama Dappy."
    provider.close()


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(401, json={"error": {"message": "invalid key"}}),
        httpx.Response(200, json={"output": "invalid"}),
        httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "function_call",
                        "call_id": "x" * 257,
                        "name": "get_dog_name",
                        "arguments": "{}",
                    }
                ]
            },
        ),
        httpx.Response(200, content=b"not-json"),
    ],
)
def test_openai_provider_translates_invalid_or_failed_responses(
    response: httpx.Response,
) -> None:
    provider = OpenAIModelProvider(
        api_key="secret-that-must-not-be-exposed",
        base_url="https://api.openai.com/v1",
        model="gpt-6-luna",
        timeout_seconds=10,
        max_output_tokens=1024,
        transport=httpx.MockTransport(lambda request: response),
    )

    with pytest.raises(ModelProviderError, match="OpenAI request failed") as captured:
        provider.complete((ConversationMessage(MessageRole.USER, "Hello"),), ())
    assert "secret-that-must-not-be-exposed" not in str(captured.value)
    provider.close()


@pytest.mark.parametrize(
    ("api_key", "base_url", "model", "timeout", "max_output_tokens"),
    [
        ("", "https://api.openai.com/v1", "gpt-6-luna", 10, 1024),
        ("key", "http://api.openai.com/v1", "gpt-6-luna", 10, 1024),
        ("key", "https://example.com/v1", "gpt-6-luna", 10, 1024),
        ("key", "https://api.openai.com/other", "gpt-6-luna", 10, 1024),
        ("key", "https://api.openai.com/v1?test=true", "gpt-6-luna", 10, 1024),
        ("key", "https://api.openai.com/v1", "", 10, 1024),
        ("key", "https://api.openai.com/v1", "gpt-6-luna", 0, 1024),
        ("key", "https://api.openai.com/v1", "gpt-6-luna", 10, 0),
        ("key", "https://api.openai.com/v1", "gpt-6-luna", 10, True),
    ],
)
def test_openai_provider_rejects_invalid_configuration(
    api_key: str,
    base_url: str,
    model: str,
    timeout: float,
    max_output_tokens: int,
) -> None:
    with pytest.raises(ValueError):
        OpenAIModelProvider(
            api_key=api_key,
            base_url=base_url,
            model=model,
            timeout_seconds=timeout,
            max_output_tokens=max_output_tokens,
        )
