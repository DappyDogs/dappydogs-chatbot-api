import argparse
import logging
import os
from datetime import UTC, datetime, tzinfo
from pathlib import Path
from typing import Protocol, cast
from uuid import uuid4
from zoneinfo import ZoneInfo

from google.auth.exceptions import GoogleAuthError
from google.cloud.firestore import Client as FirestoreClient

from dappydogs_chatbot_api.adapters.health_records import FirestoreHealthReadRepository
from dappydogs_chatbot_api.adapters.metrics import FirestoreMetricsStore
from dappydogs_chatbot_api.adapters.openai import OpenAIModelProvider
from dappydogs_chatbot_api.adapters.pending_health import FirestorePendingHealthStore
from dappydogs_chatbot_api.adapters.registered_pets import (
    EmbeddedProfileRegisteredPetsRepository,
)
from dappydogs_chatbot_api.adapters.routes import (
    FirestoreRouteClient,
    FirestoreRouteRepository,
)
from dappydogs_chatbot_api.adapters.subscriptions import (
    FirestoreSubscriptionPlanSource,
    SubscriptionFirestoreClient,
)
from dappydogs_chatbot_api.adapters.user_profiles import LocalSnapshotDogProfileRepository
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
from dappydogs_chatbot_api.application.chat_instructions import SYSTEM_INSTRUCTION
from dappydogs_chatbot_api.application.clarification_tool import build_clarification_tool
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
from dappydogs_chatbot_api.application.health_proposal_tool import (
    build_health_proposal_tool,
    build_health_update_tool,
)
from dappydogs_chatbot_api.application.health_tool import (
    build_health_query_tool,
    select_explicit_health_query,
)
from dappydogs_chatbot_api.application.metrics import (
    BufferedMetricsSink,
    MetricsRecorder,
    ModelIdentity,
)
from dappydogs_chatbot_api.application.pending_health import PendingHealthOperations
from dappydogs_chatbot_api.application.pets import GetRegisteredPets
from dappydogs_chatbot_api.application.pets_tool import build_registered_pets_tool
from dappydogs_chatbot_api.application.profile import GetDogProfile
from dappydogs_chatbot_api.application.profile_tool import build_dog_profile_tool
from dappydogs_chatbot_api.application.social import (
    respond_to_social_message,
    should_end_conversation,
)
from dappydogs_chatbot_api.application.tools import ToolDefinition, ToolRegistry
from dappydogs_chatbot_api.application.usage import (
    ConversationEvent,
    InMemoryDailyUsageLimiter,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.normalization.profile_catalogs import MOBILE_PROFILE_CATALOGS
from dappydogs_chatbot_api.normalization.routes import RouteNormalizer
from dappydogs_chatbot_api.normalization.users import UserProfileNormalizer
from dappydogs_chatbot_api.ports.health import HealthReadRepository
from dappydogs_chatbot_api.ports.model import ModelProvider
from dappydogs_chatbot_api.ports.pets import RegisteredPetsRepository
from dappydogs_chatbot_api.ports.profile import DogProfileRepository
from dappydogs_chatbot_api.ports.subscription import SubscriptionPlanSource
from dappydogs_chatbot_api.settings import Settings

LOGGER = logging.getLogger(__name__)
QUOTA_EXHAUSTED = 3
PROVIDER_UNAVAILABLE_RESPONSE = (
    "¡Vaya! Ahora mismo no puedo responderte. Inténtalo de nuevo dentro de unos minutos, por favor."
)


class _Closable(Protocol):
    def close(self) -> None: ...


class _RuntimeModelProvider(ModelProvider, Protocol):
    def close(self) -> None: ...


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
    users_directory: Path | None = None,
    *,
    profile_repository: DogProfileRepository | None = None,
    activity_service: ActivityStatisticsService | None = None,
    activity_periods: ActivityPeriodFactory | None = None,
    health_repository: HealthReadRepository | None = None,
    health_pets: RegisteredPetsRepository | None = None,
    pending_health: PendingHealthOperations | None = None,
    pending_firestore: FirestorePendingHealthStore | None = None,
    metrics_recorder: MetricsRecorder | None = None,
    external_confirmation: bool = False,
    health_writes_enabled: bool = True,
    subscription_plans: SubscriptionPlanSource | None = None,
) -> tuple[ConversationOrchestrator, _RuntimeModelProvider]:
    if profile_repository is None:
        if users_directory is None:
            raise ValueError("A profile repository or snapshot directory is required")
        normalizer = UserProfileNormalizer(MOBILE_PROFILE_CATALOGS)
        profile_repository = LocalSnapshotDogProfileRepository(users_directory, normalizer)
    repository = profile_repository
    profile_capability = GetDogProfile(repository)
    pet_profiles = EmbeddedProfileRegisteredPetsRepository(repository)
    pets_capability = GetRegisteredPets(pet_profiles)
    if (activity_service is None) is not (activity_periods is None):
        raise ValueError("activity_service and activity_periods must be configured together")
    tools: tuple[ToolDefinition, ...] = (
        build_clarification_tool(),
        build_dog_profile_tool(profile_capability),
        build_registered_pets_tool(pets_capability),
    )
    if activity_service is not None and activity_periods is not None:
        tools += (
            build_activity_summary_tool(activity_service, activity_periods),
            build_activity_comparison_tool(activity_service, activity_periods),
            build_walk_record_tool(activity_service, activity_periods),
        )
    if health_repository is not None:
        tools += (
            build_health_query_tool(
                health_repository,
                health_pets if health_pets is not None else pet_profiles,
                now=lambda: datetime.now(UTC),
                timezone=ZoneInfo(settings.activity_timezone),
            ),
        )
    if health_writes_enabled and health_repository is not None and pending_health is None:
        pending_health = PendingHealthOperations(
            health_pets if health_pets is not None else pet_profiles,
            store=pending_firestore,
        )
    if pending_health is not None:
        tools += (build_health_proposal_tool(pending_health),)
        if pending_firestore is not None:
            tools += (build_health_update_tool(pending_health, pending_firestore),)
    version = "1.5" if pending_firestore is not None else "1.4" if pending_health else "1.1"
    registry = ToolRegistry(version, tools)
    available_topics = ["el perfil de tu mascota"]
    if activity_service is not None:
        available_topics.append("sus paseos")
    if health_repository is not None:
        available_topics.append("sus registros de salud y citas")
    provider = _build_model_provider(settings)
    orchestrator = ConversationOrchestrator(
        provider,
        registry,
        InMemoryConversationStore(),
        system_instruction=SYSTEM_INSTRUCTION,
        health_confirmer=pending_firestore,
        external_confirmation=external_confirmation,
        direct_responder=respond_to_social_message,
        direct_tool_selector=select_explicit_health_query
        if health_repository is not None
        else None,
        conversation_ender=should_end_conversation,
        usage_limiter=InMemoryDailyUsageLimiter(
            settings.chat_daily_request_limit,
            premium_limit=settings.chat_daily_premium_request_limit,
            plans=subscription_plans,
            timezone=_quota_timezone(settings),
        ),
        event_recorder=_record_conversation_event,
        metrics_recorder=metrics_recorder,
        allow_direct_model_responses=False,
        out_of_scope_response=(
            "Esa consulta se sale de lo que puedo hacer aquí. "
            f"Puedo ayudarte con {', '.join(available_topics)}. ¿Qué te gustaría consultar?"
        ),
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
    parser.add_argument(
        "--emulator-metrics", action="store_true", help="Record metrics in the local demo emulator."
    )
    return parser.parse_args()


def main() -> int:
    args = parse_args()
    user_id = args.user_id or input("User document ID: ").strip()
    if not user_id:
        print("A user document ID is required.")
        return 2
    firestore_client: FirestoreClient | None = None
    metrics_buffer: BufferedMetricsSink | None = None
    try:
        settings = Settings()
        if args.emulator_metrics and (
            settings.firestore_project_id != "demo-dappydogs"
            or os.environ.get("FIRESTORE_EMULATOR_HOST") != "127.0.0.1:8180"
        ):
            raise ValueError("Metrics CLI requires the demo-dappydogs emulator at 127.0.0.1:8180")
        activity_service, activity_periods, firestore_client = _build_activity_runtime(settings)
        recorder = None
        if args.emulator_metrics:
            if firestore_client is None:
                raise ValueError("Metrics CLI requires an initialized emulator client")
            metrics_buffer = BufferedMetricsSink(
                FirestoreMetricsStore(firestore_client, event_retention_days=7)
            )
            recorder = MetricsRecorder(
                metrics_buffer,
                subject_key=os.environ.get("CHATBOT_METRICS_KEY", "").encode(),
                model_identity=ModelIdentity(provider="openai", model=settings.model_name),
            )
        orchestrator, provider = build_chat_orchestrator(
            settings,
            args.users_directory,
            activity_service=activity_service,
            activity_periods=activity_periods,
            metrics_recorder=recorder,
            pending_firestore=(
                FirestorePendingHealthStore(
                    firestore_client, timeout_seconds=settings.firestore_timeout_seconds
                )
                if firestore_client is not None
                and settings.firestore_project_id == "demo-dappydogs"
                and os.environ.get("FIRESTORE_EMULATOR_HOST") == "127.0.0.1:8180"
                else None
            ),
            health_repository=(
                FirestoreHealthReadRepository(
                    firestore_client, timeout_seconds=settings.firestore_timeout_seconds
                )
                if firestore_client is not None
                else None
            ),
            subscription_plans=(
                FirestoreSubscriptionPlanSource(
                    cast(SubscriptionFirestoreClient, firestore_client),
                    timeout_seconds=settings.firestore_timeout_seconds,
                )
                if firestore_client is not None
                else None
            ),
        )
    except (GoogleAuthError, OSError, ValueError) as error:
        if metrics_buffer is not None:
            metrics_buffer.close()
        if firestore_client is not None:
            cast(_Closable, firestore_client).close()
        print(f"Chat configuration failed: {error}")
        return 2

    principal = AuthenticatedPrincipal(uid=user_id, app_id="local-development")
    conversation_id = str(uuid4())
    try:
        if args.question:
            outcome = _run_turn(orchestrator, principal, conversation_id, args.question)
            return {2: 0, QUOTA_EXHAUSTED: 1}.get(outcome, outcome)
        print("Dappy Dogs profile chat ready. Type 'exit' to finish.")
        while True:
            question = input("> ").strip()
            if question.casefold() in {"exit", "quit"}:
                return 0
            if question:
                outcome = _run_turn(orchestrator, principal, conversation_id, question)
                if outcome in (2, QUOTA_EXHAUSTED):
                    return 0
    finally:
        provider.close()
        if metrics_buffer is not None:
            metrics_buffer.close()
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
        print("No he podido interpretar bien la consulta. ¿Puedes planteármela de otra forma?")
        return 1
    except ConversationToolUnavailableError:
        print("Ahora mismo no he podido acceder a esos datos. Prueba de nuevo en unos minutos.")
        return 1
    except ConversationLimitError:
        print("Esa consulta es demasiado larga para un solo turno. ¿La vemos por partes?")
        return 1
    except ConversationQuotaExceededError:
        print("Has alcanzado el límite diario de consultas. Podrás continuar mañana.")
        return QUOTA_EXHAUSTED
    print(result.content)
    return 2 if result.should_end else 0


if __name__ == "__main__":
    raise SystemExit(main())
