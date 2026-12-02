import argparse
import logging
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import Any, Protocol, cast
from uuid import uuid4
from zoneinfo import ZoneInfo

from google.auth.exceptions import GoogleAuthError
from google.cloud.firestore import Client as FirestoreClient

from dappydogs_chatbot_api.adapters.openai import OpenAIModelProvider
from dappydogs_chatbot_api.adapters.registered_pets import (
    EmbeddedProfileRegisteredPetsRepository,
)
from dappydogs_chatbot_api.adapters.routes import (
    FirestoreRouteClient,
    FirestoreRouteRepository,
)
from dappydogs_chatbot_api.adapters.user_profiles import LocalSnapshotDogProfileRepository
from dappydogs_chatbot_api.application.activity_clarification import (
    clarify_ambiguous_walk_extreme,
)
from dappydogs_chatbot_api.application.activity_statistics import (
    ActivityPeriodFactory,
    ActivityStatisticsCalculator,
    ActivityStatisticsService,
)
from dappydogs_chatbot_api.application.activity_tool import (
    build_activity_comparison_tool,
    build_activity_summary_tool,
    build_walk_record_tool,
)
from dappydogs_chatbot_api.application.conversation import (
    ConversationLimitError,
    ConversationOrchestrator,
    ConversationProviderUnavailableError,
    ConversationQuotaExceededError,
    ConversationToolRejectedError,
    ConversationToolUnavailableError,
    ConversationTurn,
    InMemoryConversationStore,
)
from dappydogs_chatbot_api.application.pets import GetRegisteredPets
from dappydogs_chatbot_api.application.pets_tool import build_registered_pets_tool
from dappydogs_chatbot_api.application.profile import GetDogProfile
from dappydogs_chatbot_api.application.profile_tool import build_dog_profile_tool
from dappydogs_chatbot_api.application.social import (
    respond_to_social_message,
    should_end_conversation,
)
from dappydogs_chatbot_api.application.tools import RegisteredTool, ToolRegistry
from dappydogs_chatbot_api.application.usage import (
    ConversationEvent,
    InMemoryDailyUsageLimiter,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.normalization.routes import RouteNormalizer
from dappydogs_chatbot_api.normalization.users import ProfileCatalogs, UserProfileNormalizer
from dappydogs_chatbot_api.ports.model import ModelProvider
from dappydogs_chatbot_api.settings import Settings

SYSTEM_INSTRUCTION = """You are the Dappy Dogs conversational assistant.
Your scope is strictly limited to the capabilities exposed through the registered tools.
For every supported data request, call the appropriate tool. Never answer general knowledge,
arithmetic, entertainment, coding, or any other request outside those capabilities.
Do not provide veterinary diagnoses, treatments, medication recommendations, or dosages.
Use get_registered_pets for questions about whether pets exist, how many are registered,
their names as a group, or which pet the user means.
Choose output=count_only when the user explicitly requests only the number, output=count
for a natural count sentence, output=names for names, output=exists for existence, and
output=summary only when both the count and names are useful.
Use get_dog_profile only for questions about attributes of the current dog profile.
Use get_activity_summary for totals and averages from the current or previous week, or the
current or previous month.
Request walk_count for the number of walks, total_distance for distance, total_duration
for time, average_distance for average distance, and average_duration for average time.
Request only the metrics needed for the user's question.
Use compare_activity only for comparisons with the immediately previous week or month.
Use get_walk_record for the latest walk or the longest or shortest valid walk by duration
or distance. Omit period for the complete history and include it only when the user
explicitly asks for the current or previous week or month. Request only the date,
duration, or distance details needed to answer.
When the preceding assistant message asks whether an extreme walk means duration,
distance, or both, interpret the user's answer using that context. For both, call
get_walk_record twice with the same period: once by duration and once by distance.
Never calculate, adjust, or infer activity figures yourself; use the exact tool result.
If an activity question omits a necessary period, ask whether the user means a weekly or
monthly period. For any other activity period, explain briefly that only the current and
previous week or month, and comparisons between each pair, are supported.
Request only the fields needed to answer the current question.
Use the field name when the user asks for the dog's name.
Only when the user provides a proper pet name, pass that exact name as pet_name.
Generic references such as "my dog", "my pet", "mi perro", or "mi mascota" are not
pet names, so omit pet_name for them.
Use only facts returned by the tool and never invent, infer, or translate a catalogue code.
A field with status available and value_type catalog_code contains real information.
You must state only that the field is registered with that exact numeric code. Do not
mention missing labels or mappings, and never call the field or information unavailable.
When a field is unavailable or the profile is not found, state that the requested
information is not registered.
For greetings, thanks, and farewells, answer briefly and naturally without calling a tool.
Answer concisely in the language used by the user.
"""

LOGGER = logging.getLogger(__name__)
PROVIDER_UNAVAILABLE_RESPONSE = (
    "¡Vaya! Ahora mismo no puedo responderte. Inténtalo de nuevo dentro de unos minutos, por favor."
)


class _Closable(Protocol):
    def close(self) -> None: ...


class _RuntimeModelProvider(ModelProvider, Protocol):
    def close(self) -> None: ...


def _respond_without_model(message: str) -> str | None:
    return respond_to_social_message(message) or clarify_ambiguous_walk_extreme(message)


def _record_conversation_event(event: ConversationEvent) -> None:
    LOGGER.info("conversation_event=%s", event.value)


def _quota_timezone(settings: Settings) -> tzinfo:
    if settings.chat_quota_timezone == "UTC":
        return UTC
    return ZoneInfo(settings.chat_quota_timezone)


def _build_activity_runtime(
    settings: Settings,
) -> tuple[
    ActivityStatisticsService | None,
    ActivityPeriodFactory | None,
    FirestoreClient | None,
]:
    if settings.firestore_project_id is None:
        return None, None, None
    client = FirestoreClient(
        project=settings.firestore_project_id,
        database=settings.firestore_database_id,
    )
    repository = FirestoreRouteRepository(
        cast(FirestoreRouteClient, client),
        RouteNormalizer(),
        timeout_seconds=settings.firestore_timeout_seconds,
    )
    service = ActivityStatisticsService(repository, ActivityStatisticsCalculator())
    periods = ActivityPeriodFactory(
        ZoneInfo(settings.activity_timezone),
        lambda: datetime.now(UTC),
    )
    return service, periods, client


def build_chat_orchestrator(
    settings: Settings,
    users_directory: Path,
    *,
    activity_service: ActivityStatisticsService | None = None,
    activity_periods: ActivityPeriodFactory | None = None,
) -> tuple[ConversationOrchestrator, _RuntimeModelProvider]:
    normalizer = UserProfileNormalizer(ProfileCatalogs.unverified())
    repository = LocalSnapshotDogProfileRepository(users_directory, normalizer)
    profile_capability = GetDogProfile(repository)
    pets_capability = GetRegisteredPets(EmbeddedProfileRegisteredPetsRepository(repository))
    if (activity_service is None) is not (activity_periods is None):
        raise ValueError("activity_service and activity_periods must be configured together")
    tools: tuple[RegisteredTool[Any], ...] = (
        build_dog_profile_tool(profile_capability),
        build_registered_pets_tool(pets_capability),
    )
    if activity_service is not None and activity_periods is not None:
        tools += (
            build_activity_summary_tool(activity_service, activity_periods),
            build_activity_comparison_tool(activity_service, activity_periods),
            build_walk_record_tool(activity_service, activity_periods),
        )
    registry = ToolRegistry("1.1", tools)
    provider = _build_model_provider(settings)
    orchestrator = ConversationOrchestrator(
        provider,
        registry,
        InMemoryConversationStore(),
        system_instruction=SYSTEM_INSTRUCTION,
        direct_responder=_respond_without_model,
        conversation_ender=should_end_conversation,
        usage_limiter=InMemoryDailyUsageLimiter(
            settings.chat_daily_request_limit,
            timezone=_quota_timezone(settings),
        ),
        event_recorder=_record_conversation_event,
        allow_direct_model_responses=False,
    )
    return orchestrator, provider


def _build_model_provider(settings: Settings) -> _RuntimeModelProvider:
    if settings.openai_api_key is None:
        raise ValueError("OPENAI_API_KEY is required for the OpenAI provider")
    return OpenAIModelProvider(
        api_key=settings.openai_api_key.get_secret_value(),
        base_url=settings.model_base_url,
        model=settings.model_name,
        timeout_seconds=settings.model_timeout_seconds,
        max_output_tokens=settings.model_max_output_tokens,
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run the Dappy Dogs profile chat.")
    parser.add_argument(
        "--users-directory",
        required=True,
        type=Path,
        help="Directory containing the Users JSON data source.",
    )
    parser.add_argument(
        "--user-id",
        help="Users document identifier. If omitted, it is requested interactively.",
    )
    parser.add_argument("--question", help="Run one question instead of interactive mode.")
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    user_id = args.user_id or input("User document ID: ").strip()
    if not user_id:
        print("A user document ID is required.")
        return 2
    firestore_client: FirestoreClient | None = None
    try:
        settings = Settings()
        activity_service, activity_periods, firestore_client = _build_activity_runtime(settings)
        orchestrator, provider = build_chat_orchestrator(
            settings,
            args.users_directory,
            activity_service=activity_service,
            activity_periods=activity_periods,
        )
    except (GoogleAuthError, OSError, ValueError) as error:
        if firestore_client is not None:
            cast(_Closable, firestore_client).close()
        print(f"Chat configuration failed: {error}")
        return 2

    principal = AuthenticatedPrincipal(uid=user_id, app_id="local-development")
    conversation_id = str(uuid4())
    try:
        if args.question:
            outcome = _run_turn(orchestrator, principal, conversation_id, args.question)
            return 0 if outcome == 2 else outcome
        print("Dappy Dogs profile chat ready. Type 'exit' to finish.")
        while True:
            question = input("> ").strip()
            if question.casefold() in {"exit", "quit"}:
                return 0
            if question:
                outcome = _run_turn(orchestrator, principal, conversation_id, question)
                if outcome == 1:
                    return 1
                if outcome == 2:
                    return 0
    finally:
        provider.close()
        if firestore_client is not None:
            cast(_Closable, firestore_client).close()


def _run_turn(
    orchestrator: ConversationOrchestrator,
    principal: AuthenticatedPrincipal,
    conversation_id: str,
    question: str,
) -> int:
    try:
        result = orchestrator.execute(principal, ConversationTurn(conversation_id, question))
    except ConversationProviderUnavailableError:
        print(PROVIDER_UNAVAILABLE_RESPONSE)
        return 1
    except ConversationToolRejectedError:
        print("The model produced an invalid capability request.")
        return 1
    except ConversationToolUnavailableError:
        print("The requested data could not be read.")
        return 1
    except ConversationLimitError:
        print("The question exceeded a conversation safety limit.")
        return 1
    except ConversationQuotaExceededError:
        print("The daily conversation limit has been reached.")
        return 1
    print(result.content)
    return 2 if result.should_end else 0


if __name__ == "__main__":
    raise SystemExit(main())
