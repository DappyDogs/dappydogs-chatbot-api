import os
from datetime import UTC, datetime
from unittest.mock import Mock
from uuid import uuid4

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud.firestore import Client

from dappydogs_chatbot_api.adapters.pending_health import FirestorePendingHealthStore
from dappydogs_chatbot_api.application.confirm_health import ConfirmHealthCommand
from dappydogs_chatbot_api.application.health_proposal_tool import build_health_update_tool
from dappydogs_chatbot_api.application.pending_health import (
    PendingHealthOperations,
    ProposalError,
    ProposalErrorCode,
    ProposalState,
)
from dappydogs_chatbot_api.application.tools import ToolRegistry
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.conversation import ToolCall
from dappydogs_chatbot_api.domain.pets import RegisteredPet, RegisteredPetsDirectory

pytestmark = pytest.mark.skipif(
    os.environ.get("FIRESTORE_EMULATOR_HOST") != "127.0.0.1:8180",
    reason="Requires the isolated local Firestore emulator",
)


def test_health_update_preserves_fields_and_rejects_a_concurrent_change() -> None:
    client = Client(project="demo-dappydogs", credentials=AnonymousCredentials())
    store = FirestorePendingHealthStore(client, timeout_seconds=5)
    owner = AuthenticatedPrincipal(uid=f"owner-{uuid4().hex}", app_id="test")
    outsider = AuthenticatedPrincipal(uid=f"other-{uuid4().hex}", app_id="test")
    pets = Mock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet("primary", "Dappy"),))
    operations = PendingHealthOperations(pets, store=store)
    registry = ToolRegistry("test", (build_health_update_tool(operations, store),))
    records = client.collection("Users", owner.uid, "healthRecords")
    document = records.document("appointment-test")
    original_timestamp = datetime(2026, 12, 10, 10, tzinfo=UTC)
    original = {
        "ownerUid": owner.uid,
        "recordId": document.id,
        "schemaVersion": 2,
        "petId": "dappy",
        "recordType": "appointment",
        "subject": "Análisis ficticio",
        "scheduledAt": datetime(2026, 12, 11, 11, 0, 27, tzinfo=UTC),
        "origin": "system",
        "idempotencyKey": "fixture-appointment-1",
        "createdAt": original_timestamp,
        "updatedAt": original_timestamp,
    }

    def propose(day: str, principal: AuthenticatedPrincipal = owner):
        return registry.execute(
            principal,
            registry.prepare(
                ToolCall(
                    "propose_health_update",
                    {
                        "recordType": "appointment",
                        "target_label": "análisis ficticio",
                        "appointmentDate": day,
                    },
                ),
                conversation_id="update-test",
            ),
        )

    def command(operation_id: str, version: int) -> ConfirmHealthCommand:
        return ConfirmHealthCommand(
            operation_id=operation_id,
            version=version,
            conversation_id="update-test",
            idempotency_key=f"test:{operation_id}",
        )

    try:
        document.create(original)
        assert propose("2026-12-12", outsider).proposal is None
        review = propose("2026-12-12").proposal
        assert review is not None
        assert set(review.fields) == {"scheduledAt"}
        assert review.fields["scheduledAt"] == {
            "before": "2026-12-11T11:00:27Z",
            "after": "2026-12-12T11:00:27Z",
        }
        assert document.get().to_dict() == original
        edited = operations.edit(
            owner,
            "update-test",
            review.operation_id,
            1,
            {"scheduledAt": datetime(2026, 12, 13, 11, tzinfo=UTC)},
        )
        with pytest.raises(ProposalError, match=ProposalErrorCode.STALE_VERSION):
            store.confirm(owner, command(review.operation_id, 1))
        confirmation = command(review.operation_id, edited.version)
        assert store.confirm(owner, confirmation).record_id == document.id
        assert store.confirm(owner, confirmation).replayed
        assert len(list(records.stream())) == 1
        saved = document.get().to_dict()
        assert saved is not None
        assert saved["scheduledAt"] == datetime(2026, 12, 13, 11, tzinfo=UTC)
        assert saved["createdAt"] == original_timestamp
        assert saved["subject"] == original["subject"]
        assert saved["idempotencyKey"] == original["idempotencyKey"]
        pending = propose("2026-12-14").proposal
        assert pending is not None
        document.update({"subject": "Resultado concurrente"})
        with pytest.raises(ProposalError, match=ProposalErrorCode.RECORD_CHANGED):
            store.confirm(owner, command(pending.operation_id, 1))
        assert (
            operations.get(owner, "update-test", pending.operation_id).state
            is ProposalState.PENDING
        )
        unchanged = document.get().to_dict()
        assert unchanged is not None
        assert unchanged["subject"] == "Resultado concurrente"
        assert unchanged["scheduledAt"] == saved["scheduledAt"]
    finally:
        client.close()
