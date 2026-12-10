import os
from datetime import UTC, datetime
from unittest.mock import MagicMock
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud.firestore import Client
from test_health_records import vaccination_document

from dappydogs_chatbot_api.adapters.health_records import FirestoreHealthReadRepository
from dappydogs_chatbot_api.application.conversation import ConversationTurn
from dappydogs_chatbot_api.application.health_tool import build_health_query_tool
from dappydogs_chatbot_api.application.tools import (
    InvalidToolArgumentsError,
    ToolRegistry,
)
from dappydogs_chatbot_api.chat import build_chat_orchestrator
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import ModelResponse, ToolCall
from dappydogs_chatbot_api.domain.pets import RegisteredPet, RegisteredPetsDirectory
from dappydogs_chatbot_api.ports.health import HealthPage, HealthSourceError
from dappydogs_chatbot_api.settings import Settings

PRINCIPAL = AuthenticatedPrincipal(uid="verified-user", app_id="test")
PET = "dappy"


def _pets():
    pets = MagicMock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet(PET, "Dappy"),))
    return pets


def _repository():
    client = MagicMock()
    collection = client.collection.return_value
    collection.where.return_value = collection
    collection.order_by.return_value = collection
    collection.start_after.return_value = collection
    collection.limit.return_value = collection
    snapshot = MagicMock(id="health_01")
    snapshot.to_dict.return_value = vaccination_document()
    collection.stream.return_value = [snapshot, snapshot]
    return FirestoreHealthReadRepository(client, timeout_seconds=2), client, collection, snapshot


def test_query_is_scoped_and_cursor_has_stable_tiebreaker() -> None:
    repository, client, collection, _ = _repository()
    page = repository.list_for(PRINCIPAL, "vaccination", pet_id=PET, limit=1)
    client.collection.assert_called_once_with("Users", "verified-user", "healthRecords")
    assert len(page.records) == 1
    assert page.next_cursor is not None
    repository.list_for(PRINCIPAL, "vaccination", pet_id=PET, limit=1, cursor=page.next_cursor)
    collection.start_after.assert_called_once_with(
        {"applicationDate": "2026-12-01", "__name__": collection.document.return_value}
    )
    outsider = AuthenticatedPrincipal(uid="other-user", app_id="test")
    with pytest.raises(HealthSourceError, match="cursor"):
        repository.list_for(outsider, "vaccination", pet_id=PET, limit=1, cursor=page.next_cursor)
    with pytest.raises(HealthSourceError, match="cursor"):
        repository.list_for(
            PRINCIPAL, "vaccination", pet_id="other-pet", limit=1, cursor=page.next_cursor
        )
    assert client.collection.call_count == 2


@pytest.mark.parametrize(
    ("field", "value"),
    [("schemaVersion", 3), ("ownerUid", "other-user"), ("petId", "other-pet")],
)
def test_unsupported_or_foreign_document_returns_controlled_error(field, value) -> None:
    repository, _, _, snapshot = _repository()
    snapshot.to_dict.return_value[field] = value
    with pytest.raises(HealthSourceError, match="could not be read"):
        repository.list_for(PRINCIPAL, "vaccination", pet_id=PET, limit=1)


def test_upcoming_tool_uses_local_civil_date_and_returns_only_grounded_text() -> None:
    repository = MagicMock()
    repository.list_for.return_value = HealthPage((), None)
    tool = build_health_query_tool(
        repository,
        _pets(),
        now=lambda: datetime(2026, 12, 4, 23, 30, tzinfo=UTC),
        timezone=ZoneInfo("Europe/Madrid"),
    )
    registry = ToolRegistry("test", (tool,))
    arguments = {"record_type": "vaccination", "mode": "upcoming", "limit": 1}
    request = registry.prepare(ToolCall("query_health_records", arguments))
    result = registry.execute(PRINCIPAL, request)
    assert result.content == "{}"
    assert result.final_response == "No hay próximas fechas de vacunación registradas para Dappy."
    repository.list_for.assert_called_once_with(
        PRINCIPAL, "vaccination", pet_id=PET, limit=1, upcoming_from="2026-12-05"
    )
    with pytest.raises(InvalidToolArgumentsError):
        registry.prepare(ToolCall("query_health_records", {**arguments, "uid": "other-user"}))
    with pytest.raises(InvalidToolArgumentsError):
        registry.prepare(ToolCall("query_health_records", {**arguments, "pet_id": PET}))


def test_health_queries_require_unique_authorized_pet_name() -> None:
    repository = MagicMock()
    repository.list_for.return_value = HealthPage((), None)
    pets = _pets()
    pets.list_for.return_value = RegisteredPetsDirectory(
        2, (RegisteredPet(PET, "Dappy"), RegisteredPet("other-pet", "Toby"))
    )
    tool = build_health_query_tool(
        repository, pets, now=lambda: datetime(2026, 12, 4, tzinfo=UTC), timezone=UTC
    )
    registry = ToolRegistry("test", (tool,))
    arguments = {"record_type": "vaccination", "mode": "list"}

    def run(**extra: str) -> str | None:
        call = ToolCall("query_health_records", {**arguments, **extra})
        return registry.execute(PRINCIPAL, registry.prepare(call)).final_response

    assert run() == "¿De qué mascota quieres consultar los registros?"
    assert "No encuentro" in (run(pet_name="Ajena") or "")
    repository.list_for.assert_not_called()
    assert run(pet_name=" TÓBY ") == "No hay registros de vacunación para Toby."
    repository.list_for.assert_called_once_with(
        PRINCIPAL, "vaccination", pet_id="toby", limit=5, upcoming_from=None
    )
    repository.reset_mock()
    pets.list_for.return_value = RegisteredPetsDirectory(
        2, (RegisteredPet("first", "Toby"), RegisteredPet("second", "Tóby"))
    )
    assert "más de una mascota" in (run(pet_name="toby") or "")
    repository.list_for.assert_not_called()


def test_chat_returns_health_data_without_forwarding_it_to_the_provider(
    tmp_path, monkeypatch
) -> None:
    repository, _, collection, _ = _repository()
    provider = MagicMock()
    provider.complete.side_effect = [
        ModelResponse(
            tool_calls=(
                ToolCall(
                    "query_health_records",
                    {"record_type": "vaccination", "mode": "list", "limit": 1},
                ),
            )
        ),
        ModelResponse(
            tool_calls=(
                ToolCall(
                    "query_health_records",
                    {"record_type": "vaccination", "mode": "scope"},
                ),
                ToolCall(
                    "query_health_records",
                    {"record_type": "vaccination", "mode": "scope"},
                ),
            )
        ),
    ]
    monkeypatch.setattr("dappydogs_chatbot_api.chat._build_model_provider", lambda _: provider)
    orchestrator, _ = build_chat_orchestrator(
        Settings(_env_file=None), tmp_path, health_repository=repository, health_pets=_pets()
    )
    result = orchestrator.execute(
        PRINCIPAL, ConversationTurn("health-test", "Enséñame el historial de vacunación.")
    )
    assert "Rabia" in result.content
    assert "01/12/2026" in result.content
    assert "LOT-2026-001" not in result.content
    assert provider.complete.call_count == 1
    follow_up = orchestrator.execute(
        PRINCIPAL, ConversationTurn("health-test", "¿Y de qué mascota son esos registros?")
    )
    assert follow_up.content.count("Los registros consultados corresponden a Dappy.") == 1
    assert collection.stream.call_count == 3
    messages = provider.complete.call_args.args[0]
    assert all("Rabia" not in message.content for message in messages)
    assert any("Se mostraron registros de vacunación" in message.content for message in messages)


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("y citas?", "No hay registros de cita veterinaria para Dappy."),
        ("y citas veterinarias?", "No hay registros de cita veterinaria para Dappy."),
        (
            "¿Qué citas veterinarias tengo registradas?",
            "No hay registros de cita veterinaria para Dappy.",
        ),
        (
            "¿Tengo alguna cita veterinaria próxima?",
            "No hay próximas fechas de cita veterinaria registradas para Dappy.",
        ),
    ],
)
def test_chat_routes_simple_appointment_questions(tmp_path, monkeypatch, question, expected):
    repository = MagicMock()
    repository.list_for.return_value = HealthPage((), None)
    provider = MagicMock()
    monkeypatch.setattr("dappydogs_chatbot_api.chat._build_model_provider", lambda _: provider)
    orchestrator, _ = build_chat_orchestrator(
        Settings(_env_file=None), tmp_path, health_repository=repository, health_pets=_pets()
    )
    result = orchestrator.execute(PRINCIPAL, ConversationTurn("health-test", question))
    assert result.content == expected
    assert repository.list_for.call_args.args == (PRINCIPAL, "appointment")
    provider.complete.assert_not_called()


def test_routes_registered_medication_but_not_advice() -> None:
    from dappydogs_chatbot_api.application.health_tool import select_explicit_health_query

    call = select_explicit_health_query("¿Qué medicaciones tengo registradas?")
    assert call is not None
    assert call.arguments == {"record_type": "medication", "mode": "list"}
    assert select_explicit_health_query("¿Qué medicamento debería darle a mi perro?") is None


def test_routes_explicit_vaccination_query() -> None:
    from dappydogs_chatbot_api.application.health_tool import select_explicit_health_query

    call = select_explicit_health_query("¿Qué vacunas tiene registradas?")
    assert call is not None
    assert call.arguments == {"record_type": "vaccination", "mode": "list"}


@pytest.mark.parametrize(
    "name_call",
    [
        ToolCall("get_dog_profile", {"fields": ["name"]}),
        ToolCall("get_registered_pets", {"output": "names"}),
    ],
)
def test_combines_results_from_different_capabilities(monkeypatch, name_call) -> None:
    from pathlib import Path

    repository, _, _, _ = _repository()
    provider = MagicMock()
    provider.complete.return_value = ModelResponse(
        tool_calls=(
            ToolCall("query_health_records", {"record_type": "vaccination", "mode": "list"}),
            name_call,
        )
    )
    monkeypatch.setattr("dappydogs_chatbot_api.chat._build_model_provider", lambda _: provider)
    orchestrator, _ = build_chat_orchestrator(
        Settings(_env_file=None),
        Path("tests/fixtures/users"),
        health_repository=repository,
    )
    result = orchestrator.execute(
        PRINCIPAL,
        ConversationTurn("health-test", "¿Qué vacunas tengo y cómo se llama mi perro?"),
    )
    assert "Rabia" in result.content
    assert "Dappy" in result.content
    assert "Tu perro se llama Dappy." not in result.content
    assert "Tu mascota se llama Dappy." not in result.content
    assert "no identifican una mascota concreta" not in result.content


@pytest.mark.skipif(
    os.environ.get("FIRESTORE_EMULATOR_HOST") != "127.0.0.1:8180",
    reason="Requires the isolated local Firestore emulator",
)
def test_health_repository_against_emulator() -> None:
    client = Client(project="demo-dappydogs", credentials=AnonymousCredentials())
    repository = FirestoreHealthReadRepository(client, timeout_seconds=5)
    owner = AuthenticatedPrincipal(uid=f"owner-{uuid4().hex}", app_id="test")
    outsider = AuthenticatedPrincipal(uid=f"other-{uuid4().hex}", app_id="test")
    try:
        for principal in (owner, outsider):
            for record_id in ("health_01", "health_02"):
                document = vaccination_document()
                document.update(ownerUid=principal.uid, recordId=record_id)
                client.collection("Users", principal.uid, "healthRecords").document(record_id).set(
                    document
                )
        other_pet = vaccination_document()
        other_pet.update(ownerUid=owner.uid, recordId="other-pet-record", petId="other-pet")
        client.collection("Users", owner.uid, "healthRecords").document("other-pet-record").set(
            other_pet
        )
        first = repository.list_for(owner, "vaccination", pet_id=PET, limit=1)
        assert [record.record_id for record in first.records] == ["health_02"]
        assert first.next_cursor is not None
        second = repository.list_for(
            owner, "vaccination", pet_id=PET, limit=1, cursor=first.next_cursor
        )
        assert [record.record_id for record in second.records] == ["health_01"]
        assert second.next_cursor is None
        upcoming = repository.list_for(
            owner, "vaccination", pet_id=PET, limit=10, upcoming_from="2027-12-01"
        )
        assert [record.record_id for record in upcoming.records] == ["health_01", "health_02"]
        assert all(record.owner_uid == owner.uid for record in upcoming.records)
        assert (
            repository.list_for(
                owner, "vaccination", pet_id=PET, limit=10, upcoming_from="2027-12-02"
            ).records
            == ()
        )
    finally:
        client.close()
