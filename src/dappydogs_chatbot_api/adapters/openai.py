import json
from collections import deque
from collections.abc import Mapping, Sequence
from math import isfinite
from typing import Any, cast
from urllib.parse import urlparse

import httpx

from dappydogs_chatbot_api.domain.conversation import (
    ConversationMessage,
    MessageRole,
    ModelResponse,
    ModelUsage,
    ToolCall,
)
from dappydogs_chatbot_api.ports.model import ModelProviderError, ModelTool


class OpenAIModelProvider:
    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        model: str,
        timeout_seconds: float,
        max_output_tokens: int,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        normalized_key = api_key.strip()
        normalized_base_url = base_url.rstrip("/")
        normalized_model = model.strip()
        parsed_url = urlparse(normalized_base_url)
        if not normalized_key:
            raise ValueError("api_key cannot be empty")
        if (
            parsed_url.scheme != "https"
            or parsed_url.hostname != "api.openai.com"
            or parsed_url.port is not None
            or parsed_url.username is not None
            or parsed_url.password is not None
            or parsed_url.path != "/v1"
            or parsed_url.params
            or parsed_url.query
            or parsed_url.fragment
        ):
            raise ValueError("base_url must be the OpenAI API v1 HTTPS endpoint")
        if not normalized_model:
            raise ValueError("model cannot be empty")
        if not isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
        if isinstance(max_output_tokens, bool) or not 1 <= max_output_tokens <= 16_384:
            raise ValueError("max_output_tokens must be between 1 and 16384")
        self._model = normalized_model
        self._max_output_tokens = max_output_tokens
        self._client = httpx.Client(
            base_url=normalized_base_url,
            headers={
                "Authorization": f"Bearer {normalized_key}",
                "Content-Type": "application/json",
            },
            timeout=timeout_seconds,
            transport=transport,
        )

    def close(self) -> None:
        self._client.close()

    def complete(
        self,
        messages: Sequence[ConversationMessage],
        tools: Sequence[ModelTool],
    ) -> ModelResponse:
        payload: dict[str, Any] = {
            "model": self._model,
            "input": self._input_payload(messages),
            "max_output_tokens": self._max_output_tokens,
            "store": False,
        }
        if tools:
            payload["tools"] = [
                {
                    "type": "function",
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": tool.parameters,
                    "strict": False,
                }
                for tool in tools
            ]
        try:
            response = self._client.post("/responses", json=payload)
            response.raise_for_status()
            return self._parse_response(response.json())
        except (httpx.HTTPError, ValueError, TypeError, KeyError) as error:
            raise ModelProviderError("OpenAI request failed") from error

    @staticmethod
    def _input_payload(messages: Sequence[ConversationMessage]) -> list[dict[str, Any]]:
        payload: list[dict[str, Any]] = []
        pending_calls: deque[ToolCall] = deque()
        for message in messages:
            if message.role is MessageRole.TOOL:
                call = OpenAIModelProvider._take_pending_call(pending_calls, message.tool_name)
                if call.call_id is None:
                    raise ValueError("OpenAI tool output requires a call id")
                payload.append(
                    {
                        "type": "function_call_output",
                        "call_id": call.call_id,
                        "output": message.content,
                    }
                )
                continue
            if message.content:
                payload.append({"role": message.role.value, "content": message.content})
            for call in message.tool_calls:
                if call.call_id is None:
                    raise ValueError("OpenAI function call requires a call id")
                payload.append(
                    {
                        "type": "function_call",
                        "call_id": call.call_id,
                        "name": call.name,
                        "arguments": json.dumps(
                            dict(call.arguments),
                            ensure_ascii=False,
                            separators=(",", ":"),
                            sort_keys=True,
                        ),
                    }
                )
                pending_calls.append(call)
        return payload

    @staticmethod
    def _take_pending_call(pending_calls: deque[ToolCall], tool_name: str | None) -> ToolCall:
        if tool_name is None:
            raise ValueError("OpenAI tool output requires a tool name")
        for index, call in enumerate(pending_calls):
            if call.name == tool_name:
                del pending_calls[index]
                return call
        raise ValueError("OpenAI tool output has no matching function call")

    @staticmethod
    def _parse_response(body: object) -> ModelResponse:
        if not isinstance(body, Mapping):
            raise ValueError("invalid OpenAI response")
        raw_output = body.get("output")
        if not isinstance(raw_output, list | tuple):
            raise ValueError("invalid OpenAI output")
        text_parts: list[str] = []
        calls: list[ToolCall] = []
        for item in raw_output:
            if not isinstance(item, Mapping):
                raise ValueError("invalid OpenAI output item")
            item_type = item.get("type")
            if item_type == "message":
                text_parts.extend(OpenAIModelProvider._parse_message_content(item.get("content")))
            elif item_type == "function_call":
                calls.append(OpenAIModelProvider._parse_function_call(item))
        content = "".join(text_parts).strip() or None
        usage = body.get("usage", {})
        if not isinstance(usage, Mapping):
            raise ValueError("invalid OpenAI usage")
        input_tokens = usage.get("input_tokens")
        output_tokens = usage.get("output_tokens")
        return ModelResponse(
            content=content,
            tool_calls=tuple(calls),
            usage=ModelUsage(
                prompt_tokens=input_tokens if isinstance(input_tokens, int) else None,
                completion_tokens=output_tokens if isinstance(output_tokens, int) else None,
            ),
        )

    @staticmethod
    def _parse_message_content(raw_content: object) -> list[str]:
        if not isinstance(raw_content, list | tuple):
            raise ValueError("invalid OpenAI message content")
        text_parts: list[str] = []
        for part in raw_content:
            if not isinstance(part, Mapping):
                raise ValueError("invalid OpenAI content item")
            if part.get("type") == "output_text":
                text = part.get("text")
                if not isinstance(text, str):
                    raise ValueError("invalid OpenAI output text")
                text_parts.append(text)
        return text_parts

    @staticmethod
    def _parse_function_call(item: Mapping[object, object]) -> ToolCall:
        name = item.get("name")
        call_id = item.get("call_id")
        raw_arguments = item.get("arguments")
        if not isinstance(name, str) or not isinstance(call_id, str):
            raise ValueError("invalid OpenAI function call")
        if not isinstance(raw_arguments, str):
            raise ValueError("invalid OpenAI function arguments")
        arguments = json.loads(raw_arguments)
        if not isinstance(arguments, Mapping):
            raise ValueError("invalid OpenAI function arguments")
        return ToolCall(
            name=name,
            arguments=cast(Mapping[str, Any], arguments),
            call_id=call_id,
        )
