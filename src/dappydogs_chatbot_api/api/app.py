from importlib.metadata import version
from typing import Any

from fastapi import FastAPI

from dappydogs_chatbot_api.api.conversation import build_conversation_router
from dappydogs_chatbot_api.api.errors import register_error_handlers
from dappydogs_chatbot_api.api.health import router as health_router
from dappydogs_chatbot_api.api.health_confirmation import build_health_confirmation_router
from dappydogs_chatbot_api.api.http import HttpBoundaryMiddleware
from dappydogs_chatbot_api.api.metrics import build_metrics_router
from dappydogs_chatbot_api.application.authentication import AuthenticateRequest
from dappydogs_chatbot_api.application.confirm_health import ConfirmHealth
from dappydogs_chatbot_api.application.conversation import ConversationOrchestrator
from dappydogs_chatbot_api.application.metrics import MetricsStore
from dappydogs_chatbot_api.settings import Settings, get_settings


class ChatbotAPI(FastAPI):
    def openapi(self) -> dict[str, Any]:
        schema = super().openapi()
        schemas = schema.setdefault("components", {}).setdefault("securitySchemes", {})
        schemas["FirebaseAuth"] = {"type": "http", "scheme": "bearer"}
        schemas["FirebaseAppCheck"] = {
            "type": "apiKey",
            "in": "header",
            "name": "X-Firebase-AppCheck",
        }
        for path, operations in schema.get("paths", {}).items():
            if path.startswith("/v1/"):
                for operation in operations.values():
                    operation["security"] = [{"FirebaseAuth": [], "FirebaseAppCheck": []}]
        return schema


def create_app(
    settings: Settings | None = None,
    authenticator: AuthenticateRequest | None = None,
    *,
    health_confirmer: ConfirmHealth | None = None,
    orchestrator: ConversationOrchestrator | None = None,
    metrics_store: MetricsStore | None = None,
    metrics_operators: frozenset[str] = frozenset(),
    metrics_subject_key: bytes | None = None,
) -> FastAPI:
    resolved_settings = settings or get_settings()
    app = ChatbotAPI(
        title=resolved_settings.service_name,
        version=version("dappydogs-chatbot-api"),
        docs_url=None if resolved_settings.is_production else "/docs",
        redoc_url=None,
    )
    app.state.settings = resolved_settings
    app.state.authenticator = authenticator
    register_error_handlers(app)
    app.include_router(health_router)
    if orchestrator is not None:
        app.include_router(build_conversation_router(orchestrator))
    if health_confirmer is not None:
        app.include_router(build_health_confirmation_router(health_confirmer))
    if metrics_store is not None:
        if metrics_subject_key is None:
            raise ValueError("A metrics subject key is required for operator lookups")
        app.include_router(
            build_metrics_router(metrics_store, metrics_operators, subject_key=metrics_subject_key)
        )
    app.add_middleware(
        HttpBoundaryMiddleware,
        max_request_body_bytes=resolved_settings.max_request_body_bytes,
        request_timeout_seconds=resolved_settings.request_timeout_seconds,
    )
    return app


app = create_app()
