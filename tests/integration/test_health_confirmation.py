import os
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock
from uuid import uuid4

import pytest
from google.api_core.exceptions import DeadlineExceeded
from google.auth.credentials import AnonymousCredentials
from google.cloud.firestore import Client

from dappydogs_chatbot_api.adapters.pending_health import FirestorePendingHealthStore
from dappydogs_chatbot_api.application.confirm_health import ConfirmHealthCommand
from dappydogs_chatbot_api.application.pending_health import (
    PendingHealthOperations,
    ProposalError,
    ProposalErrorCode,
    ProposalInput,
    ProposalState,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.health import validate_health_record
from dappydogs_chatbot_api.domain.pets import RegisteredPet, RegisteredPetsDirectory

pytestmark = pytest.mark.skipif(
    os.environ.get("FIRESTORE_EMULATOR_HOST") != "127.0.0.1:8180",
    reason="Requires the local Firestore emulator",
)


def test_confirmation_is_atomic_isolated_and_idempotent(monkeypatch) -> None:
    client = Client(project="demo-dappydogs", credentials=AnonymousCredentials())
    now = datetime.now(UTC)
    store = FirestorePendingHealthStore(client, timeout_seconds=5, clock=lambda: now)
    owner = AuthenticatedPrincipal(uid=f"owner-{uuid4().hex}", app_id="test")
    outsider = AuthenticatedPrincipal(uid=f"other-{uuid4().hex}", app_id="test")
    pets = Mock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet("primary", "Dappy"),))
    proposals = PendingHealthOperations(pets, store=store, clock=lambda: now)
    records = client.collection("Users", owner.uid, "healthRecords")
    draft = ProposalInput(
        fields={
            "recordType": "appointment",
            "subject": "Revisión ficticia",
            "scheduledAt": "2026-12-11T12:00:00+01:00",
        }
    )
    try:
        proposal = proposals.propose(owner, "conversation", draft)
        command = ConfirmHealthCommand(
            operation_id=proposal.operation_id,
            conversation_id="conversation",
            version=proposal.version,
            idempotency_key="test-confirmation-key",
        )
        with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_FOUND):
            store.confirm(outsider, command)
        edited = proposals.edit(owner, "conversation", proposal.operation_id, 1, draft.fields)
        with pytest.raises(ProposalError, match=ProposalErrorCode.STALE_VERSION):
            store.confirm(owner, command)
        assert not list(records.stream())
        command = command.model_copy(update={"version": edited.version})
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(lambda _: store.confirm(owner, command), range(2)))
        assert sorted(result.replayed for result in results) == [False, True]
        assert {result.record_id for result in results} == {proposal.operation_id}
        (saved,) = tuple(records.stream())
        fields = saved.to_dict()
        assert fields is not None
        record = validate_health_record(fields, expected_pet_id="dappy")
        assert record.record_id == proposal.operation_id
        assert record.created_at == record.updated_at
        consumed = proposals.get(owner, "conversation", proposal.operation_id)
        assert consumed.state is ProposalState.CONSUMED
        assert store.confirm(owner, command).replayed
        with pytest.raises(ProposalError, match=ProposalErrorCode.IDEMPOTENCY_CONFLICT):
            store.confirm(
                owner, command.model_copy(update={"idempotency_key": "different-test-key"})
            )

        timeout_proposal = proposals.propose(owner, "conversation", draft)
        timeout_command = command.model_copy(
            update={
                "operation_id": timeout_proposal.operation_id,
                "version": 1,
                "idempotency_key": "timeout-confirmation-key",
            }
        )
        original_batch = client.batch

        def batch_with_lost_response():
            batch = original_batch()
            commit = batch.commit

            def commit_then_timeout(**kwargs):
                commit(**kwargs)
                raise DeadlineExceeded("Simulated lost commit response")

            batch.commit = commit_then_timeout
            return batch

        with monkeypatch.context() as patch:
            patch.setattr(client, "batch", batch_with_lost_response)
            with pytest.raises(ProposalError, match=ProposalErrorCode.SOURCE_UNAVAILABLE):
                store.confirm(owner, timeout_command)
        assert store.confirm(owner, timeout_command).replayed

        cancelled = proposals.propose(owner, "conversation", draft)
        proposals.cancel(owner, "conversation", cancelled.operation_id, 1)
        with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_PENDING):
            store.confirm(
                owner,
                command.model_copy(
                    update={
                        "operation_id": cancelled.operation_id,
                        "version": 1,
                        "idempotency_key": "cancelled-confirmation-key",
                    }
                ),
            )
        pending = proposals.propose(owner, "conversation", draft)
        with pytest.raises(ProposalError, match=ProposalErrorCode.IDEMPOTENCY_CONFLICT):
            store.confirm(
                owner,
                command.model_copy(update={"operation_id": pending.operation_id, "version": 1}),
            )
        now += timedelta(minutes=16)
        with pytest.raises(ProposalError, match=ProposalErrorCode.EXPIRED):
            store.confirm(
                owner,
                command.model_copy(
                    update={
                        "operation_id": pending.operation_id,
                        "version": 1,
                        "idempotency_key": "another-confirmation-key",
                    }
                ),
            )
        assert len(list(records.stream())) == 2
    finally:
        client.close()
