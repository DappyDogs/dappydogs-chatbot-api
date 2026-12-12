import json
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any

from pydantic import BaseModel, ConfigDict, ValidationError

from dappydogs_chatbot_api.application.pending_health import ProposalReview
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import HealthFlowContext, ToolCall
from dappydogs_chatbot_api.ports.model import ModelTool


class ToolArguments(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


@dataclass(frozen=True, slots=True)
class ToolResult:
    payload: Mapping[str, Any]
    final_response: str | None = None
    history_summary: str | None = None
    pet_name: str | None = None
    pet_name_only: bool = False
    proposal: ProposalReview | None = None
    pending_follow_up: ToolCall | None = None
    health_flow: HealthFlowContext | None = None

    def __post_init__(self) -> None:
        if self.final_response is not None and not self.final_response.strip():
            raise ValueError("final_response cannot be blank")


type ToolOutput = Mapping[str, Any] | ToolResult
type ToolHandler[ArgumentsT: ToolArguments] = Callable[
    [AuthenticatedPrincipal, ArgumentsT], ToolOutput
]


class ToolRegistryError(Exception):
    """Base error for rejected model-requested tool execution."""


class UnknownToolError(ToolRegistryError):
    pass


class InvalidToolArgumentsError(ToolRegistryError):
    pass


class InvalidToolResultError(ToolRegistryError):
    pass


class ToolExecutionError(Exception):
    """Signal a controlled application dependency failure during tool execution."""


@dataclass(frozen=True, slots=True)
class PreparedToolCall:
    execute: Callable[[AuthenticatedPrincipal], ToolOutput]
    context_hint: str | None = None


@dataclass(frozen=True, slots=True)
class ExecutedToolResult:
    content: str
    final_response: str | None
    history_summary: str | None = None
    pet_name: str | None = None
    pet_name_only: bool = False
    proposal: ProposalReview | None = None
    pending_follow_up: ToolCall | None = None
    health_flow: HealthFlowContext | None = None


@dataclass(frozen=True, slots=True)
class _ToolContract[ArgumentsT: ToolArguments]:
    name: str
    description: str
    arguments_type: type[ArgumentsT]

    def model_contract(self) -> ModelTool:
        return ModelTool(
            name=self.name,
            description=self.description,
            parameters=self.arguments_type.model_json_schema(),
        )


@dataclass(frozen=True, slots=True)
class RegisteredTool[ArgumentsT: ToolArguments](_ToolContract[ArgumentsT]):
    handler: ToolHandler[ArgumentsT]


@dataclass(frozen=True, slots=True)
class RegisteredConversationTool[ArgumentsT: ToolArguments](_ToolContract[ArgumentsT]):
    handler: Callable[[AuthenticatedPrincipal, ArgumentsT, str], ToolOutput]


type ToolDefinition = RegisteredTool[Any] | RegisteredConversationTool[Any]

_CONTEXT_FIELDS = {
    "get_registered_pets": ("output",),
    "get_dog_profile": ("fields",),
    "get_activity_summary": ("period", "metrics"),
    "compare_activity": ("comparison",),
    "get_walk_record": ("operation", "period", "details"),
    "query_health_records": ("record_type", "mode"),
    "ask_clarification": ("detail",),
}
_CONTEXT_LITERALS = {
    "appointment",
    "vaccination",
    "deworming",
    "medication",
    "list",
    "upcoming",
    "scope",
    "pet",
    "profile_fact",
    "activity_period",
    "walk_criterion",
    "health_category",
    "health_record",
    "health_change",
}


def _capability_hint(name: str, arguments: ToolArguments) -> str | None:
    if name not in _CONTEXT_FIELDS:
        return None
    parts = []
    for field in _CONTEXT_FIELDS[name]:
        value = getattr(arguments, field, None)
        if isinstance(value, StrEnum):
            parts.append(f"{field}={value.value}")
        elif isinstance(value, str) and value in _CONTEXT_LITERALS:
            parts.append(f"{field}={value}")
        elif (
            isinstance(value, tuple) and value and all(isinstance(item, StrEnum) for item in value)
        ):
            parts.append(f"{field}={','.join(item.value for item in value)}")
    return f"{name} ({'; '.join(parts)})" if parts else name


class ToolRegistry:
    def __init__(
        self,
        version: str,
        tools: tuple[ToolDefinition, ...] = (),
        *,
        max_result_bytes: int = 32_768,
    ) -> None:
        if not version.strip():
            raise ValueError("registry version cannot be empty")
        if max_result_bytes < 1:
            raise ValueError("max_result_bytes must be positive")
        by_name: dict[str, ToolDefinition] = {}
        for tool in tools:
            if not tool.name.strip() or tool.name in by_name:
                raise ValueError("tool names must be non-empty and unique")
            if not tool.description.strip():
                raise ValueError("tool descriptions cannot be empty")
            by_name[tool.name] = tool
        self._version = version
        self._tools = MappingProxyType(by_name)
        self._max_result_bytes = max_result_bytes

    @property
    def version(self) -> str:
        return self._version

    def model_contracts(self) -> tuple[ModelTool, ...]:
        return tuple(tool.model_contract() for tool in self._tools.values())

    def prepare(self, call: ToolCall, *, conversation_id: str | None = None) -> PreparedToolCall:
        tool = self._tools.get(call.name)
        if tool is None:
            raise UnknownToolError
        try:
            validated = tool.arguments_type.model_validate(call.arguments)
        except ValidationError as error:
            raise InvalidToolArgumentsError from error
        if isinstance(tool, RegisteredConversationTool):
            if conversation_id is None:
                raise InvalidToolArgumentsError
            return PreparedToolCall(
                execute=lambda principal: tool.handler(principal, validated, conversation_id),
                context_hint=_capability_hint(call.name, validated),
            )
        return PreparedToolCall(
            execute=lambda principal: tool.handler(principal, validated),
            context_hint=_capability_hint(call.name, validated),
        )

    def execute(
        self, principal: AuthenticatedPrincipal, prepared: PreparedToolCall
    ) -> ExecutedToolResult:
        output = prepared.execute(principal)
        if isinstance(output, ToolResult):
            result = output.payload
            final_response = output.final_response
        else:
            result = output
            final_response = None
        try:
            serialized = json.dumps(
                dict(result), ensure_ascii=False, separators=(",", ":"), sort_keys=True
            )
        except (TypeError, ValueError) as error:
            raise InvalidToolResultError from error
        if len(serialized.encode("utf-8")) > self._max_result_bytes:
            raise InvalidToolResultError
        if (
            final_response is not None
            and len(final_response.encode("utf-8")) > self._max_result_bytes
        ):
            raise InvalidToolResultError
        return ExecutedToolResult(
            content=serialized,
            final_response=final_response,
            history_summary=output.history_summary if isinstance(output, ToolResult) else None,
            pet_name=output.pet_name if isinstance(output, ToolResult) else None,
            pet_name_only=isinstance(output, ToolResult) and output.pet_name_only,
            proposal=output.proposal if isinstance(output, ToolResult) else None,
            pending_follow_up=output.pending_follow_up if isinstance(output, ToolResult) else None,
            health_flow=output.health_flow if isinstance(output, ToolResult) else None,
        )
