from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from threading import RLock
from typing import Protocol

from dappydogs_chatbot_api.application.confirm_health import ConfirmHealth, ConfirmHealthCommand
from dappydogs_chatbot_api.application.health_proposal_tool import continue_appointment_date
from dappydogs_chatbot_api.application.pending_health import (
    ProposalError,
    ProposalErrorCode,
    ProposalReview,
    acknowledges_proposal,
    explicitly_confirms_proposal,
)
from dappydogs_chatbot_api.application.safety import (
    OUT_OF_SCOPE_RESPONSE,
    VeterinarySafetyPolicy,
)
from dappydogs_chatbot_api.application.tools import (
    ToolExecutionError,
    ToolRegistry,
    ToolRegistryError,
)
from dappydogs_chatbot_api.application.usage import (
    ConversationEvent,
    ConversationEventRecorder,
    UnlimitedUsageLimiter,
    UsageLimiter,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import (
    ConversationMessage,
    MessageRole,
    ModelResponse,
    ToolCall,
)
from dappydogs_chatbot_api.ports.model import ModelProvider, ModelProviderError


class ConversationError(Exception):
    """Base error for a controlled conversational failure."""


class ConversationProviderUnavailableError(ConversationError):
    pass


class ConversationToolRejectedError(ConversationError):
    pass


class ConversationToolUnavailableError(ConversationError):
    pass


class ConversationLimitError(ConversationError):
    pass


class ConversationQuotaExceededError(ConversationError):
    pass


@dataclass(frozen=True, slots=True)
class ConversationTurn:
    conversation_id: str
    user_message: str

    def __post_init__(self) -> None:
        if not self.conversation_id.strip():
            raise ValueError("conversation_id cannot be empty")
        if not self.user_message.strip():
            raise ValueError("user_message cannot be empty")


@dataclass(frozen=True, slots=True)
class ConversationResult:
    content: str
    should_end: bool = False
    proposals: tuple[ProposalReview, ...] = ()


@dataclass(slots=True)
class _StoredConversation:
    messages: deque[ConversationMessage]
    expires_at: datetime


class ConversationStore(Protocol):
    def load(
        self, principal: AuthenticatedPrincipal, conversation_id: str
    ) -> tuple[ConversationMessage, ...]: ...

    def save(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        messages: Sequence[ConversationMessage],
    ) -> None: ...


class InMemoryConversationStore:
    def __init__(
        self,
        *,
        max_messages: int = 20,
        ttl: timedelta = timedelta(minutes=30),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if max_messages < 2:
            raise ValueError("max_messages must be at least two")
        if ttl <= timedelta(0):
            raise ValueError("ttl must be positive")
        self._max_messages = max_messages
        self._ttl = ttl
        self._clock = clock
        self._conversations: dict[tuple[str, str], _StoredConversation] = {}
        self._lock = RLock()

    def load(
        self, principal: AuthenticatedPrincipal, conversation_id: str
    ) -> tuple[ConversationMessage, ...]:
        with self._lock:
            key = (principal.uid, conversation_id)
            stored = self._conversations.get(key)
            if stored is None:
                return ()
            if stored.expires_at <= self._clock():
                del self._conversations[key]
                return ()
            return tuple(stored.messages)

    def save(
        self,
        principal: AuthenticatedPrincipal,
        conversation_id: str,
        messages: Sequence[ConversationMessage],
    ) -> None:
        with self._lock:
            key = (principal.uid, conversation_id)
            self._conversations[key] = _StoredConversation(
                messages=deque(messages[-self._max_messages :], maxlen=self._max_messages),
                expires_at=self._clock() + self._ttl,
            )


class ConversationOrchestrator:
    def __init__(
        self,
        provider: ModelProvider,
        registry: ToolRegistry,
        store: ConversationStore,
        *,
        system_instruction: str,
        direct_responder: Callable[[str], str | None] | None = None,
        health_confirmer: ConfirmHealth | None = None,
        direct_tool_selector: Callable[[str], ToolCall | None] | None = None,
        conversation_ender: Callable[[str], bool] | None = None,
        safety_policy: VeterinarySafetyPolicy | None = None,
        usage_limiter: UsageLimiter | None = None,
        event_recorder: ConversationEventRecorder | None = None,
        max_tool_rounds: int = 3,
        max_tool_calls_per_round: int = 4,
        max_user_message_chars: int = 8_000,
        max_model_response_chars: int = 16_000,
        allow_direct_model_responses: bool = True,
        out_of_scope_response: str = OUT_OF_SCOPE_RESPONSE,
    ) -> None:
        if not system_instruction.strip():
            raise ValueError("system_instruction cannot be empty")
        if max_tool_rounds < 1:
            raise ValueError("max_tool_rounds must be positive")
        if max_tool_calls_per_round < 1:
            raise ValueError("max_tool_calls_per_round must be positive")
        if max_user_message_chars < 1:
            raise ValueError("max_user_message_chars must be positive")
        if max_model_response_chars < 1:
            raise ValueError("max_model_response_chars must be positive")
        if not out_of_scope_response.strip():
            raise ValueError("out_of_scope_response cannot be empty")
        self._provider = provider
        self._registry = registry
        self._store = store
        self._system_instruction = system_instruction
        self._direct_responder = direct_responder
        self._health_confirmer = health_confirmer
        self._direct_tool_selector = direct_tool_selector
        self._conversation_ender = conversation_ender or (lambda message: False)
        self._safety_policy = safety_policy or VeterinarySafetyPolicy()
        self._usage_limiter = usage_limiter or UnlimitedUsageLimiter()
        self._event_recorder = event_recorder or (lambda event: None)
        self._max_tool_rounds = max_tool_rounds
        self._max_tool_calls_per_round = max_tool_calls_per_round
        self._max_user_message_chars = max_user_message_chars
        self._max_model_response_chars = max_model_response_chars
        self._allow_direct_model_responses = allow_direct_model_responses
        self._out_of_scope_response = out_of_scope_response

    def execute(
        self,
        principal: AuthenticatedPrincipal,
        turn: ConversationTurn,
    ) -> ConversationResult:
        if len(turn.user_message) > self._max_user_message_chars:
            raise ConversationLimitError
        history = list(self._store.load(principal, turn.conversation_id))
        history.append(ConversationMessage(MessageRole.USER, turn.user_message))
        safety_response = self._safety_policy.refusal_for_input(turn.user_message)
        if safety_response is not None:
            self._event_recorder(ConversationEvent.SAFETY_INPUT_REFUSED)
            history.append(ConversationMessage(MessageRole.ASSISTANT, safety_response))
            self._store.save(principal, turn.conversation_id, history)
            return ConversationResult(safety_response)
        if (
            len(history) >= 2
            and history[-2].proposal_review_shown
            and acknowledges_proposal(turn.user_message)
        ):
            content = (
                "Gracias por revisar los datos. Esta versión del chat aún no puede guardarlos."
            )
            references = history[-2].proposal_refs
            if self._health_confirmer is not None:
                content = self._confirm_health_turn(principal, turn, references)
            history.append(
                ConversationMessage(
                    MessageRole.ASSISTANT,
                    content,
                    proposal_review_shown=True,
                    proposal_refs=references,
                )
            )
            self._store.save(principal, turn.conversation_id, history)
            return ConversationResult(content)
        if self._direct_responder is not None:
            direct_response = self._direct_responder(turn.user_message)
            if direct_response is not None:
                history.append(ConversationMessage(MessageRole.ASSISTANT, direct_response))
                self._store.save(principal, turn.conversation_id, history)
                return ConversationResult(
                    direct_response,
                    should_end=self._conversation_ender(turn.user_message),
                )
        if not self._usage_limiter.try_consume(principal):
            self._event_recorder(ConversationEvent.QUOTA_REJECTED)
            raise ConversationQuotaExceededError
        self._event_recorder(ConversationEvent.QUOTA_CONSUMED)
        provider_messages = [
            ConversationMessage(MessageRole.SYSTEM, self._system_instruction),
            *(replace(message, pending_follow_up=None, proposal_refs=()) for message in history),
        ]

        tool_rounds = 0
        direct_call = (
            self._direct_tool_selector(turn.user_message)
            if self._direct_tool_selector is not None
            else None
        )
        if direct_call is None and len(history) >= 2:
            direct_call = continue_appointment_date(
                turn.user_message, history[-2].pending_follow_up
            )
        while True:
            try:
                if direct_call is not None:
                    response = ModelResponse(tool_calls=(direct_call,))
                    direct_call = None
                else:
                    response = self._provider.complete(
                        provider_messages, self._registry.model_contracts()
                    )
            except ModelProviderError as error:
                raise ConversationProviderUnavailableError from error

            if (
                response.content is not None
                and len(response.content) > self._max_model_response_chars
            ):
                raise ConversationLimitError
            if len(response.tool_calls) > self._max_tool_calls_per_round:
                raise ConversationLimitError

            if response.content is not None:
                safety_response = self._safety_policy.refusal_for_output(response.content)
                if safety_response is not None:
                    self._event_recorder(ConversationEvent.SAFETY_OUTPUT_REFUSED)
                    history.append(ConversationMessage(MessageRole.ASSISTANT, safety_response))
                    self._store.save(principal, turn.conversation_id, history)
                    return ConversationResult(safety_response)

            if not response.tool_calls:
                if response.content is None:
                    raise ConversationProviderUnavailableError
                if not self._allow_direct_model_responses and tool_rounds == 0:
                    history.append(
                        ConversationMessage(MessageRole.ASSISTANT, self._out_of_scope_response)
                    )
                    self._store.save(principal, turn.conversation_id, history)
                    return ConversationResult(self._out_of_scope_response)
                assistant_message = ConversationMessage(MessageRole.ASSISTANT, response.content)
                history.append(assistant_message)
                self._store.save(principal, turn.conversation_id, history)
                return ConversationResult(response.content)

            if tool_rounds >= self._max_tool_rounds:
                raise ConversationLimitError
            tool_rounds += 1
            try:
                prepared_calls = tuple(
                    self._registry.prepare(call, conversation_id=turn.conversation_id)
                    for call in response.tool_calls
                )
            except ToolRegistryError as error:
                raise ConversationToolRejectedError from error
            provider_messages.append(
                ConversationMessage(
                    MessageRole.ASSISTANT,
                    response.content or "",
                    tool_calls=response.tool_calls,
                )
            )
            executed_results = []
            for call, prepared in zip(response.tool_calls, prepared_calls, strict=True):
                try:
                    result = self._registry.execute(principal, prepared)
                except ToolExecutionError as error:
                    raise ConversationToolUnavailableError from error
                except ToolRegistryError as error:
                    raise ConversationToolRejectedError from error
                executed_results.append(result)
                provider_messages.append(
                    ConversationMessage(MessageRole.TOOL, result.content, tool_name=call.name)
                )
            final_responses = tuple(
                result.final_response
                for result in executed_results
                if result.final_response is not None
            )
            if final_responses:
                if len(final_responses) != len(executed_results):
                    raise ConversationToolRejectedError
                named_pets = {
                    result.pet_name
                    for result in executed_results
                    if not result.pet_name_only and result.pet_name is not None
                }
                visible_results = tuple(
                    (result, response)
                    for result, response in zip(executed_results, final_responses, strict=True)
                    if not (result.pet_name_only and result.pet_name in named_pets)
                )
                final_responses = tuple(response for _, response in visible_results)
                separator = "\n\n" if any("\n" in item for item in final_responses) else " "
                content = separator.join(dict.fromkeys(final_responses))
                safety_response = self._safety_policy.refusal_for_output(content)
                if safety_response is not None:
                    self._event_recorder(ConversationEvent.SAFETY_OUTPUT_REFUSED)
                    content = safety_response
                history_content = safety_response or separator.join(
                    result.history_summary or response for result, response in visible_results
                )
                proposals = tuple(
                    result.proposal
                    for result, _ in visible_results
                    if safety_response is None and result.proposal is not None
                )
                follow_ups = tuple(
                    result.pending_follow_up
                    for result, _ in visible_results
                    if safety_response is None and result.pending_follow_up is not None
                )
                history.append(
                    ConversationMessage(
                        MessageRole.ASSISTANT,
                        history_content,
                        proposal_review_shown=bool(proposals),
                        proposal_refs=tuple(
                            (item.operation_id, item.version) for item in proposals
                        ),
                        pending_follow_up=follow_ups[0] if len(follow_ups) == 1 else None,
                    )
                )
                self._store.save(principal, turn.conversation_id, history)
                return ConversationResult(content, proposals=proposals)

    def _confirm_health_turn(
        self,
        principal: AuthenticatedPrincipal,
        turn: ConversationTurn,
        references: tuple[tuple[str, int], ...],
    ) -> str:
        if not explicitly_confirms_proposal(turn.user_message):
            return "Si quieres guardar la propuesta, escribe «Confirmo»."
        if len(references) != 1:
            return "Para guardar un registro, revisa y confirma una sola propuesta cada vez."
        confirmer = self._health_confirmer
        if confirmer is None:
            raise RuntimeError("Missing health confirmation service")
        operation_id, version = references[0]
        command = ConfirmHealthCommand(
            operation_id=operation_id,
            conversation_id=turn.conversation_id,
            version=version,
            idempotency_key=f"chat:{operation_id}",
        )
        try:
            confirmation = confirmer.confirm(principal, command)
        except ProposalError as error:
            if error.code is ProposalErrorCode.SOURCE_UNAVAILABLE:
                return "No he podido verificar el guardado. Puedes escribir «Confirmo» otra vez."
            return "Esta propuesta ya no se puede guardar. Vuelve a preparar y revisar los datos."
        if confirmation.replayed:
            return "El registro ya estaba guardado."
        return "He guardado el registro."
