from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from types import MappingProxyType
from typing import Any, Literal


class MessageRole(StrEnum):
    SYSTEM = "system"
    USER = "user"
    ASSISTANT = "assistant"
    TOOL = "tool"


@dataclass(frozen=True, slots=True)
class HealthFlowContext:
    record_type: Literal["vaccination", "deworming", "medication", "appointment"]
    stage: Literal[
        "listed", "collect_create", "select_target", "describe_change", "supply_time", "review"
    ]
    choice_count: int = 0
    missing_fields: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class ToolCall:
    name: str
    arguments: Mapping[str, Any]
    call_id: str | None = None

    def __post_init__(self) -> None:
        if not self.name.strip():
            raise ValueError("tool name cannot be empty")
        if self.call_id is not None:
            if not self.call_id.strip():
                raise ValueError("tool call id cannot be empty")
            if len(self.call_id) > 256:
                raise ValueError("tool call id cannot exceed 256 characters")
        object.__setattr__(self, "arguments", MappingProxyType(dict(self.arguments)))


@dataclass(frozen=True, slots=True)
class ConversationMessage:
    role: MessageRole
    content: str
    tool_name: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    proposal_review_shown: bool = False
    proposal_refs: tuple[tuple[str, int], ...] = ()
    pending_follow_up: ToolCall | None = None
    health_flow: HealthFlowContext | None = None
    capability_hints: tuple[str, ...] = ()
    review_summary: str | None = None

    def __post_init__(self) -> None:
        if not self.content.strip() and not self.tool_calls:
            raise ValueError("message content cannot be empty")
        if self.role is MessageRole.TOOL and not self.tool_name:
            raise ValueError("tool messages require a tool name")
        if self.role is not MessageRole.TOOL and self.tool_name is not None:
            raise ValueError("only tool messages can have a tool name")
        if self.tool_calls and self.role is not MessageRole.ASSISTANT:
            raise ValueError("only assistant messages can contain tool calls")


@dataclass(frozen=True, slots=True)
class ModelUsage:
    prompt_tokens: int | None = None
    completion_tokens: int | None = None

    def __post_init__(self) -> None:
        for value in (self.prompt_tokens, self.completion_tokens):
            if value is not None and value < 0:
                raise ValueError("token counts cannot be negative")


@dataclass(frozen=True, slots=True)
class ModelResponse:
    content: str | None = None
    tool_calls: tuple[ToolCall, ...] = ()
    usage: ModelUsage = ModelUsage()

    def __post_init__(self) -> None:
        if self.content is not None and not self.content.strip():
            raise ValueError("response content cannot be blank")
        if self.content is None and not self.tool_calls:
            raise ValueError("response requires content or at least one tool call")
