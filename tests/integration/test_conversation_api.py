import logging
import os
from collections.abc import Sequence
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from google.auth.credentials import AnonymousCredentials
from google.cloud.firestore import Client

from dappydogs_chatbot_api.adapters.pending_health import FirestorePendingHealthStore
from dappydogs_chatbot_api.api.app import create_app
from dappydogs_chatbot_api.application.authentication import AuthenticateRequest
from dappydogs_chatbot_api.application.conversation import (
    ConversationOrchestrator,
    InMemoryConversationStore,
)
from dappydogs_chatbot_api.application.metrics import MetricsRecorder, ModelIdentity, TurnEvent
from dappydogs_chatbot_api.application.tools import ToolRegistry
from dappydogs_chatbot_api.chat import build_chat_orchestrator
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import (
    ConversationMessage,
    MessageRole,
    ModelResponse,
    ModelUsage,
    ToolCall,
)
from dappydogs_chatbot_api.ports.authentication import (
    TokenVerificationError,
    VerifiedAppIdentity,
    VerifiedUserIdentity,
)
from dappydogs_chatbot_api.ports.model import ModelTool
from dappydogs_chatbot_api.settings import Settings


class Verifier:
    def verify_app_token(self, token: str) -> VerifiedAppIdentity:
        if token != "test-app-token":
            raise TokenVerificationError
        return VerifiedAppIdentity("test-app")

    def verify_user_token(self, token: str) -> VerifiedUserIdentity:
        if token not in {"first", "second"}:
            raise TokenVerificationError
        return VerifiedUserIdentity(token)


class Provider:
    def __init__(self) -> None:
        self.calls = 0

    def complete(
        self, messages: Sequence[ConversationMessage], tools: Sequence[ModelTool]
    ) -> ModelResponse:
        self.calls += 1
        users = sum(message.role is MessageRole.USER for message in messages)
        return ModelResponse(content=f"User turns: {users}", usage=ModelUsage(8, 3))


class Sink:
    def __init__(self) -> None:
        self.events: list[TurnEvent] = []

    def emit(self, event: TurnEvent) -> None:
        self.events.append(event)


def test_http_conversation_authentication_continuity_scope_and_metrics(
    caplog: pytest.LogCaptureFixture, request: pytest.FixtureRequest
) -> None:
    verifier = Verifier()
    sink = Sink()
    provider = Provider()
    logger = logging.getLogger("dappydogs_chatbot_api.http")
    logger.addHandler(caplog.handler)
    request.addfinalizer(lambda: logger.removeHandler(caplog.handler))
    orchestrator = ConversationOrchestrator(
        provider,
        ToolRegistry("1"),
        InMemoryConversationStore(),
        system_instruction="Example",
        metrics_recorder=MetricsRecorder(
            sink, subject_key=b"x" * 32, model_identity=ModelIdentity(provider="test", model="one")
        ),
    )
    app = create_app(
        authenticator=AuthenticateRequest(verifier, verifier), orchestrator=orchestrator
    )
    path = "/v1/chat/messages"
    headers = {"Authorization": "Bearer first", "X-Firebase-AppCheck": "test-app-token"}
    with TestClient(app) as client:
        assert client.post(path, json={"message": "Test"}).status_code == 401
        assert (
            client.post(
                path, headers={**headers, "X-Firebase-AppCheck": "bad"}, json={"message": "Test"}
            ).status_code
            == 401
        )
        assert client.post(path, headers=headers, json={"message": "  "}).status_code == 422
        assert (
            client.post(
                path, headers=headers, json={"message": "Test", "uid": "second"}
            ).status_code
            == 422
        )
        assert not sink.events
        assert provider.calls == 0

        response = client.post(path, headers=headers, json={"message": "First turn"})
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json()["content"] == "User turns: 1"
        conversation_id = response.json()["conversation_id"]
        command = {"message": "Follow-up", "conversation_id": conversation_id}
        assert client.post(path, headers=headers, json=command).json()["content"] == "User turns: 2"
        assert (
            client.post(
                path, headers={**headers, "Authorization": "Bearer second"}, json=command
            ).json()["content"]
            == "User turns: 1"
        )

        schema = client.get("/openapi.json").json()
        assert schema["paths"][path]["post"]["security"] == [
            {"FirebaseAuth": [], "FirebaseAppCheck": []}
        ]
    assert len(sink.events) == 3
    assert [event.input_tokens for event in sink.events] == [8, 8, 8]
    assert [event.output_tokens for event in sink.events] == [3, 3, 3]
    assert sink.events[0].subject == sink.events[1].subject != sink.events[2].subject
    outcomes = [
        record
        for record in caplog.records
        if getattr(record, "authentication_result", None) in {"missing", "rejected"}
    ]
    assert [record.authentication_result for record in outcomes] == ["missing", "rejected"]
    assert all(
        not hasattr(record, "uid") and not hasattr(record, "input_tokens") for record in outcomes
    )
    assert "test-app-token" not in caplog.text


@pytest.mark.skipif(
    os.environ.get("FIRESTORE_EMULATOR_HOST") != "127.0.0.1:8180",
    reason="Requires the local Firestore emulator",
)
def test_http_proposes_and_only_the_confirmation_endpoint_writes(monkeypatch) -> None:
    firestore = Client(project="demo-dappydogs", credentials=AnonymousCredentials())
    store = FirestorePendingHealthStore(firestore, timeout_seconds=5)
    provider = Mock()
    provider.complete.return_value = ModelResponse(
        tool_calls=(
            ToolCall(
                "propose_health_record",
                {
                    "recordType": "appointment",
                    "pet_name": "Dappy",
                    "subject": "Revision",
                    "appointmentDate": "2027-01-03",
                    "appointmentTime": "12:00",
                },
            ),
        ),
    )
    monkeypatch.setattr("dappydogs_chatbot_api.chat._build_model_provider", lambda _: provider)
    orchestrator, _ = build_chat_orchestrator(
        Settings(_env_file=None),
        Path("tests/fixtures/users"),
        pending_firestore=store,
        external_confirmation=True,
        health_repository=Mock(),
    )
    authenticator = Mock(spec=AuthenticateRequest)
    authenticator.execute.return_value = AuthenticatedPrincipal("verified-user", "test")
    app = create_app(authenticator=authenticator, orchestrator=orchestrator, health_confirmer=store)
    headers = {"Authorization": "Bearer test", "X-Firebase-AppCheck": "test"}
    with TestClient(app) as client:
        response = client.post(
            "/v1/chat/messages",
            headers=headers,
            json={"message": "Apunta una cita para Dappy el 03/01/2027 a las 12:00"},
        )
        assert response.status_code == 200
        reply = response.json()
        (proposal,) = reply["proposals"]
        record = firestore.document(
            "Users", "verified-user", "healthRecords", proposal["operation_id"]
        )
        assert not record.get().exists
        ack = client.post(
            "/v1/chat/messages",
            headers=headers,
            json={"conversation_id": reply["conversation_id"], "message": "Confirmo"},
        )
        assert ack.status_code == 200
        assert not record.get().exists
        command = {
            "conversation_id": reply["conversation_id"],
            "operation_id": proposal["operation_id"],
            "version": proposal["version"],
            "idempotency_key": "test-confirmation-key",
        }
        confirmation = client.post("/v1/health-records/confirm", headers=headers, json=command)
        assert confirmation.status_code == 200
        assert confirmation.json()["replayed"] is False
        assert record.get().exists
        replay = client.post("/v1/health-records/confirm", headers=headers, json=command)
        assert replay.json()["replayed"] is True
