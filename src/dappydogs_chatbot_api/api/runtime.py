from collections.abc import AsyncIterator
from contextlib import ExitStack, asynccontextmanager
from typing import cast
from uuid import uuid4

from fastapi import FastAPI
from firebase_admin import delete_app, initialize_app  # type: ignore[import-untyped]

from dappydogs_chatbot_api.adapters.firebase_authentication import FirebaseTokenVerifier
from dappydogs_chatbot_api.adapters.health_records import FirestoreHealthReadRepository
from dappydogs_chatbot_api.adapters.metrics import FirestoreMetricsStore
from dappydogs_chatbot_api.adapters.pending_health import FirestorePendingHealthStore
from dappydogs_chatbot_api.adapters.user_profiles import (
    FirestoreClient,
    FirestoreDogProfileRepository,
)
from dappydogs_chatbot_api.api.app import create_app
from dappydogs_chatbot_api.application.authentication import AuthenticateRequest
from dappydogs_chatbot_api.application.metrics import (
    BufferedMetricsSink,
    MetricsRecorder,
    ModelIdentity,
)
from dappydogs_chatbot_api.chat import _build_activity_runtime, build_chat_orchestrator
from dappydogs_chatbot_api.normalization.profile_catalogs import MOBILE_PROFILE_CATALOGS
from dappydogs_chatbot_api.normalization.users import UserProfileNormalizer
from dappydogs_chatbot_api.settings import Settings, get_settings


def create_service(settings: Settings | None = None) -> FastAPI:
    """Explicit service factory; importing the base app never initializes cloud resources."""
    settings = settings or get_settings()
    project = settings.firestore_project_id
    if project is None:
        raise ValueError("DAPPYDOGS_FIRESTORE_PROJECT_ID is required")
    if settings.openai_api_key is None:
        raise ValueError("OPENAI_API_KEY is required")

    with ExitStack() as resources:
        firebase = initialize_app(options={"projectId": project}, name=f"chat-api-{uuid4().hex}")
        resources.callback(delete_app, firebase)
        verifier = FirebaseTokenVerifier(firebase)
        activity, periods, client = _build_activity_runtime(settings)
        if client is None:
            raise RuntimeError("Firestore was not initialized")
        # Firestore's underlying gRPC client is not exposed as a portable public close API.
        timeout = settings.firestore_timeout_seconds
        pending = (
            FirestorePendingHealthStore(client, timeout_seconds=timeout)
            if settings.api_health_writes_enabled
            else None
        )
        recorder = None
        if settings.api_metrics_key is not None:
            sink = BufferedMetricsSink(FirestoreMetricsStore(client, event_retention_days=7))
            resources.callback(sink.close)
            recorder = MetricsRecorder(
                sink,
                subject_key=settings.api_metrics_key.get_secret_value().encode(),
                model_identity=ModelIdentity(provider="openai", model=settings.model_name),
            )
        orchestrator, provider = build_chat_orchestrator(
            settings,
            profile_repository=FirestoreDogProfileRepository(
                cast(FirestoreClient, client), UserProfileNormalizer(MOBILE_PROFILE_CATALOGS)
            ),
            activity_service=activity,
            activity_periods=periods,
            health_repository=FirestoreHealthReadRepository(client, timeout_seconds=timeout),
            pending_firestore=pending,
            metrics_recorder=recorder,
            health_writes_enabled=pending is not None,
            external_confirmation=pending is not None,
        )
        resources.callback(provider.close)
        app = create_app(
            settings,
            AuthenticateRequest(verifier, verifier),
            health_confirmer=pending,
            orchestrator=orchestrator,
        )
        cleanup = resources.pop_all()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        with cleanup:
            yield

    app.router.lifespan_context = lifespan
    return app
