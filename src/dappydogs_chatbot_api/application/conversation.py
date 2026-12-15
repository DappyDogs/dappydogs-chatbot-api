import logging
import re
from collections import deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
from threading import RLock
from time import monotonic
from typing import Protocol

from dappydogs_chatbot_api.application.confirm_health import ConfirmHealth, ConfirmHealthCommand
from dappydogs_chatbot_api.application.health_proposal_tool import (
    continue_appointment_date,
    ground_health_update,
    health_update_intent,
    is_health_only_query,
)
from dappydogs_chatbot_api.application.metrics import MetricsRecorder, TurnMetrics
from dappydogs_chatbot_api.application.pending_health import (
    ProposalError,
    ProposalErrorCode,
    ProposalReview,
    acknowledges_proposal,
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
    HealthFlowContext,
    MessageRole,
    ModelResponse,
    ModelUsage,
    ToolCall,
)
from dappydogs_chatbot_api.ports.model import ModelProvider, ModelProviderError

_LOGGER = logging.getLogger(__name__)
_SAVED = "He guardado el registro."
_REPLAYED = "El registro ya estaba guardado."
_RECALL = re.compile(
    r"\b(?:qu[eé]|cu[aá]l|recu[eé]rdame)\b.{0,90}"
    r"\b(?:hab[ií]a(?:mos)? (?:cambiado|modificado|corregido|guardado)|"
    r"cambi[eé]|cambiamos|modifiqu[eé]|modificamos|correg[ií]|corregimos)\b",
    re.IGNORECASE,
)
_REVIEW_PROMPT = (
    "¿Quieres guardar esta propuesta? Puedes responder «Sí», «Los datos están bien» "
    "o decirme qué quieres corregir."
)


def _health_context_message(flow: HealthFlowContext) -> ConversationMessage:
    guidance = {
        "listed": "The last reply listed records. A follow-up may refer to this category.",
        "collect_create": "The user is supplying missing details for a new record. "
        "Continue with propose_health_record if they answer the pending question.",
        "select_target": "An update is waiting for the user to identify one existing record. "
        "For a selection, call propose_health_update with the label/date the user gave. "
        "Leave the target unset when the choice is unclear.",
        "describe_change": "An existing record was selected. If the user is answering what "
        "to change, call propose_health_update and extract only their requested changes. "
        "The server retains the selected record, so omit the label unless they identify another.",
        "supply_time": "The user was asked for a new appointment time. Extract a short time "
        "reply as appointmentTime using propose_health_update. Preserve the date.",
        "review": "The previous reply displayed a proposal. Approval is handled by the server. "
        "Do not create a replacement proposal or claim that anything was saved.",
    }[flow.stage]
    fields = ", ".join(flow.missing_fields)
    supplemental = (f" Options shown: {flow.choice_count}." if flow.choice_count else "") + (
        f" Missing fields: {fields}." if fields else ""
    )
    return ConversationMessage(
        MessageRole.SYSTEM,
        f"Server conversation state: recordType={flow.record_type}, stage={flow.stage}. "
        f"{guidance}{supplemental} If the user changes topic, use the appropriate other tool.",
    )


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
        max_conversations: int = 1024,
        ttl: timedelta = timedelta(minutes=30),
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        if max_messages < 2:
            raise ValueError("max_messages must be at least two")
        if max_conversations < 1:
            raise ValueError("max_conversations must be positive")
        if ttl <= timedelta(0):
            raise ValueError("ttl must be positive")
        self._max_messages = max_messages
        self._max_conversations = max_conversations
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
            self._conversations.pop(key, None)
            if len(self._conversations) >= self._max_conversations:
                del self._conversations[next(iter(self._conversations))]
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
        external_confirmation: bool = False,
        direct_tool_selector: Callable[[str], ToolCall | None] | None = None,
        conversation_ender: Callable[[str], bool] | None = None,
        safety_policy: VeterinarySafetyPolicy | None = None,
        usage_limiter: UsageLimiter | None = None,
        event_recorder: ConversationEventRecorder | None = None,
        metrics_recorder: MetricsRecorder | None = None,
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
        self._external_confirmation = external_confirmation
        self._direct_tool_selector = direct_tool_selector
        self._conversation_ender = conversation_ender or (lambda message: False)
        self._safety_policy = safety_policy or VeterinarySafetyPolicy()
        self._usage_limiter = usage_limiter or UnlimitedUsageLimiter()
        self._event_recorder = event_recorder or (lambda event: None)
        self._metrics_recorder = metrics_recorder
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
        started = monotonic()
        metrics = TurnMetrics()
        try:
            return self._execute(principal, turn, metrics)
        except ConversationQuotaExceededError:
            metrics.outcome = "quota"
            raise
        except Exception:
            metrics.outcome = "failed"
            raise
        finally:
            if self._metrics_recorder is not None:
                self._metrics_recorder.record(
                    principal.uid, metrics, int((monotonic() - started) * 1000)
                )

    def _execute(
        self,
        principal: AuthenticatedPrincipal,
        turn: ConversationTurn,
        metrics: TurnMetrics,
    ) -> ConversationResult:
        if len(turn.user_message) > self._max_user_message_chars:
            raise ConversationLimitError
        history = list(self._store.load(principal, turn.conversation_id))
        previous = history[-1] if history else None
        history.append(ConversationMessage(MessageRole.USER, turn.user_message))
        safety_response = self._safety_policy.refusal_for_input(turn.user_message)
        if safety_response is not None:
            metrics.outcome = "safety"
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
            if self._external_confirmation:
                content = "Para guardarlo, confirma la propuesta desde la aplicación."
            elif self._health_confirmer is not None:
                content = self._confirm_health_turn(principal, turn, references)
                metrics.capabilities.add("health")
                metrics.health_write_confirmed = content == _SAVED
            review_summary = history[-2].review_summary
            history_content = content
            if content in {_SAVED, _REPLAYED} and review_summary:
                history_content += f" Resumen del cambio confirmado: {review_summary}"
            history.append(
                ConversationMessage(
                    MessageRole.ASSISTANT,
                    history_content,
                    proposal_review_shown=True,
                    proposal_refs=references,
                    review_summary=review_summary,
                    health_flow=previous.health_flow if previous is not None else None,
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
            *(
                replace(
                    message,
                    pending_follow_up=None,
                    proposal_refs=(),
                    review_summary=None,
                    health_flow=None,
                    capability_hints=(),
                )
                for message in history
            ),
        ]
        if previous is not None and previous.health_flow is not None:
            provider_messages.insert(1, _health_context_message(previous.health_flow))
        recent_topics = [
            " + ".join(message.capability_hints)
            for message in history
            if message.role is MessageRole.ASSISTANT and message.capability_hints
        ][-3:]
        if recent_topics:
            provider_messages.insert(
                1,
                ConversationMessage(
                    MessageRole.SYSTEM,
                    "Recent tool topics, oldest first. Reuse details only when the user "
                    "refers to them: " + " / ".join(recent_topics),
                ),
            )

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
        contracts = self._registry.model_contracts()
        recall_only = (
            direct_call is None
            and bool(_RECALL.search(turn.user_message))
            and not re.search(
                r"\by\s+(?:dime|consulta|busca|mu[eé]strame|cu[aá]nt|qu[eé]|a qu[eé])",
                turn.user_message,
                re.IGNORECASE,
            )
        )
        if recall_only:
            contracts = ()
            provider_messages.insert(
                1,
                ConversationMessage(
                    MessageRole.SYSTEM,
                    "This is conversation recall. Answer naturally using only prior turns. "
                    "A server confirmation summary proves that the change was saved then, "
                    "even if an earlier proposal preview said it was unsaved. "
                    "Distinguish a proposal from a confirmed change. Say if the detail is "
                    "missing. Do not assert the current state of any record.",
                ),
            )
        pending_edit = history[-2].pending_follow_up if len(history) >= 2 else None
        edit_type = (
            health_update_intent(turn.user_message, history[-2] if len(history) >= 2 else None)
            if direct_call is None
            and any(tool.name == "propose_health_update" for tool in contracts)
            else None
        )
        if edit_type is not None:
            provider_messages.insert(
                1,
                ConversationMessage(
                    MessageRole.SYSTEM,
                    f"Use propose_health_update with recordType={edit_type} for this edit. "
                    "Only extract stated changes and explicitly identified target details.",
                ),
            )
        while True:
            try:
                if direct_call is not None:
                    response = ModelResponse(tool_calls=(direct_call,))
                    direct_call = None
                else:
                    try:
                        response = self._provider.complete(provider_messages, contracts)
                    except ModelProviderError:
                        metrics.usage(ModelUsage())
                        raise
                    metrics.usage(response.usage)
                    if _LOGGER.isEnabledFor(logging.DEBUG):
                        known_tools = {
                            contract.name: contract.parameters.get("properties", {})
                            for contract in contracts
                        }
                        _LOGGER.debug(
                            "model_tool_selection=%s",
                            [
                                (
                                    call.name,
                                    sorted(call.arguments.keys() & known_tools[call.name].keys()),
                                )
                                for call in response.tool_calls
                                if call.name in known_tools
                            ],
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
                    metrics.outcome = "safety"
                    self._event_recorder(ConversationEvent.SAFETY_OUTPUT_REFUSED)
                    history.append(ConversationMessage(MessageRole.ASSISTANT, safety_response))
                    self._store.save(principal, turn.conversation_id, history)
                    return ConversationResult(safety_response)

            if edit_type is not None and (
                not response.tool_calls
                or all(call.name == "ask_clarification" for call in response.tool_calls)
            ):
                response = ModelResponse(
                    tool_calls=(ToolCall("propose_health_update", {"recordType": edit_type}),)
                )
            tool_calls = () if recall_only else response.tool_calls
            tool_calls = tuple(
                ground_health_update(
                    call
                    if edit_type is None or call.arguments.get("recordType") == edit_type
                    else ToolCall(call.name, {"recordType": edit_type}, call.call_id),
                    turn.user_message,
                    pending_edit,
                )
                if call.name == "propose_health_update"
                else call
                for call in tool_calls
            )
            if is_health_only_query(turn.user_message) and any(
                call.name == "query_health_records" for call in tool_calls
            ):
                tool_calls = tuple(
                    call
                    for call in tool_calls
                    if call.name
                    not in {"get_activity_summary", "compare_activity", "get_walk_record"}
                )
            if not tool_calls:
                if response.content is None:
                    raise ConversationProviderUnavailableError
                if not self._allow_direct_model_responses and tool_rounds == 0 and not recall_only:
                    metrics.outcome = "unsupported"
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
                    for call in tool_calls
                )
            except ToolRegistryError as error:
                raise ConversationToolRejectedError from error
            provider_messages.append(
                ConversationMessage(
                    MessageRole.ASSISTANT,
                    response.content or "",
                    tool_calls=tool_calls,
                )
            )
            executed_results = []
            for call, prepared in zip(tool_calls, prepared_calls, strict=True):
                try:
                    result = self._registry.execute(principal, prepared)
                except ToolExecutionError as error:
                    raise ConversationToolUnavailableError from error
                except ToolRegistryError as error:
                    raise ConversationToolRejectedError from error
                executed_results.append(result)
                metrics.tool(call.name)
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
                    metrics.outcome = "safety"
                    content = safety_response
                history_content = safety_response or separator.join(
                    result.history_summary or response for result, response in visible_results
                )
                proposals = tuple(
                    result.proposal
                    for result, _ in visible_results
                    if safety_response is None and result.proposal is not None
                )
                if len(proposals) == 1:
                    prompt = (
                        "Revisa la propuesta y pulsa Confirmar para guardarla."
                        if self._external_confirmation
                        else _REVIEW_PROMPT
                        if self._health_confirmer is not None
                        else None
                    )
                    if prompt is not None:
                        content = f"{content}\n\n{prompt}"
                        history_content = f"{history_content}\n\n{prompt}"
                follow_ups = tuple(
                    result.pending_follow_up
                    for result, _ in visible_results
                    if safety_response is None and result.pending_follow_up is not None
                )
                flows = {
                    result.health_flow
                    for result, _ in visible_results
                    if safety_response is None and result.health_flow is not None
                }
                history.append(
                    ConversationMessage(
                        MessageRole.ASSISTANT,
                        history_content,
                        proposal_review_shown=bool(proposals),
                        review_summary=(
                            next(
                                (
                                    result.history_summary
                                    for result, _ in visible_results
                                    if result.proposal is not None
                                ),
                                None,
                            )
                            if len(proposals) == 1
                            else None
                        ),
                        proposal_refs=tuple(
                            (item.operation_id, item.version) for item in proposals
                        ),
                        pending_follow_up=follow_ups[0] if len(follow_ups) == 1 else None,
                        health_flow=flows.pop() if len(flows) == 1 else None,
                        capability_hints=tuple(
                            dict.fromkeys(
                                prepared.context_hint
                                for prepared in prepared_calls
                                if safety_response is None and prepared.context_hint is not None
                            )
                        ),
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
            if error.code is ProposalErrorCode.RECORD_CHANGED:
                return (
                    "El registro cambió desde la revisión. Pide el cambio de nuevo para revisarlo."
                )
            return "Esta propuesta ya no se puede guardar. Vuelve a preparar y revisar los datos."
        if confirmation.replayed:
            return _REPLAYED
        return _SAVED
