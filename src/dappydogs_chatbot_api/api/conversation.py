from datetime import datetime
from threading import Lock
from uuid import uuid4

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from dappydogs_chatbot_api.api.authentication import Principal
from dappydogs_chatbot_api.api.errors import ErrorEnvelope, error_response
from dappydogs_chatbot_api.application.conversation import (
    ConversationLimitError,
    ConversationOrchestrator,
    ConversationProviderUnavailableError,
    ConversationQuotaExceededError,
    ConversationToolRejectedError,
    ConversationToolUnavailableError,
    ConversationTurn,
)


class ChatMessage(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, strict=True)

    conversation_id: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")
    message: str = Field(min_length=1, max_length=8000)


class ChatProposal(BaseModel):
    operation_id: str
    version: int
    expires_at: datetime
    pet_name: str
    fields: dict[str, object]


class ChatReply(BaseModel):
    conversation_id: str
    content: str
    should_end: bool
    proposals: tuple[ChatProposal, ...]


def build_conversation_router(orchestrator: ConversationOrchestrator) -> APIRouter:
    router = APIRouter()
    locks = tuple(Lock() for _ in range(256))

    @router.post(
        "/v1/chat/messages",
        response_model=ChatReply,
        responses={
            code: {"model": ErrorEnvelope} for code in (401, 409, 413, 422, 429, 502, 503, 504)
        },
    )
    def send_message(
        request: Request, response: Response, command: ChatMessage, principal: Principal
    ) -> ChatReply | JSONResponse:
        conversation_id = command.conversation_id or uuid4().hex
        lock = locks[hash((principal.uid, conversation_id)) % len(locks)]
        if not lock.acquire(blocking=False):
            return error_response(
                request,
                status_code=409,
                code="conversation_busy",
                message="Another message is being processed. Try again shortly.",
            )
        try:
            result = orchestrator.execute(
                principal, ConversationTurn(conversation_id, command.message)
            )
        except (
            ConversationQuotaExceededError,
            ConversationLimitError,
            ConversationProviderUnavailableError,
            ConversationToolUnavailableError,
            ConversationToolRejectedError,
        ) as error:
            mapping: dict[type[Exception], tuple[int, str, str]] = {
                ConversationQuotaExceededError: (429, "daily_limit", "Daily limit reached."),
                ConversationLimitError: (422, "turn_limit", "Conversation turn limit exceeded."),
                ConversationProviderUnavailableError: (
                    503,
                    "provider_unavailable",
                    "Please try again in a few minutes.",
                ),
                ConversationToolUnavailableError: (
                    503,
                    "data_unavailable",
                    "Requested data is unavailable.",
                ),
                ConversationToolRejectedError: (
                    502,
                    "invalid_model_request",
                    "The requested operation could not be completed.",
                ),
            }
            status, code, message = mapping[type(error)]
            return error_response(request, status_code=status, code=code, message=message)
        finally:
            lock.release()
        response.headers["Cache-Control"] = "no-store"
        return ChatReply(
            conversation_id=conversation_id,
            content=result.content,
            should_end=result.should_end,
            proposals=tuple(
                ChatProposal(
                    operation_id=item.operation_id,
                    version=item.version,
                    expires_at=item.expires_at,
                    pet_name=item.pet_name,
                    fields=dict(item.fields),
                )
                for item in result.proposals
            ),
        )

    return router
