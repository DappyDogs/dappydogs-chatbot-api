from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from unittest.mock import Mock

import pytest

from dappydogs_chatbot_api.application.pending_health import (
    PendingHealthOperations,
    ProposalError,
    ProposalErrorCode,
    ProposalInput,
    ProposalState,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.domain.health import AppointmentRecord
from dappydogs_chatbot_api.domain.pets import RegisteredPet, RegisteredPetsDirectory

OWNER = AuthenticatedPrincipal(uid="verified-user", app_id="test")
OTHER = AuthenticatedPrincipal(uid="other-user", app_id="test")
SESSION = "test-conversation"
NOW = datetime(2026, 12, 10, 10, tzinfo=UTC)
FIELDS: dict[str, object] = {
    "recordType": "appointment",
    "subject": "Revisión ficticia",
    "scheduledAt": "2026-12-11T12:00:00+01:00",
}


@pytest.fixture
def operations() -> PendingHealthOperations:
    pets = Mock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet("primary", "Dappy"),))
    return PendingHealthOperations(pets, clock=lambda: NOW)


def test_proposal_is_normalized_and_edited_by_replacing_the_payload(operations):
    proposed = operations.propose(OWNER, SESSION, ProposalInput(fields=FIELDS))
    assert proposed.state is ProposalState.PENDING
    assert proposed.record.pet_id == "dappy"
    assert isinstance(proposed.record, AppointmentRecord)
    assert proposed.record.scheduled_at == datetime(2026, 12, 11, 11, tzinfo=UTC)
    assert proposed.record.idempotency_key == proposed.operation_id
    with pytest.raises(ProposalError, match=ProposalErrorCode.INVALID_RECORD):
        operations.edit(OWNER, SESSION, proposed.operation_id, 1, {"subject": "Incomplete"})
    assert operations.get(OWNER, SESSION, proposed.operation_id) == proposed
    edited = operations.edit(
        OWNER, SESSION, proposed.operation_id, 1, {**FIELDS, "subject": "Seguimiento ficticio"}
    )
    assert edited.version == 2
    assert edited.expires_at == proposed.expires_at
    assert edited.record.record_id == proposed.record.record_id
    with pytest.raises(ProposalError, match=ProposalErrorCode.STALE_VERSION):
        operations.for_confirmation(OWNER, SESSION, proposed.operation_id, 1)
    assert operations.for_confirmation(OWNER, SESSION, proposed.operation_id, 2) == edited


def test_owner_and_conversation_must_match_and_cancel_is_terminal(operations):
    proposed = operations.propose(OWNER, SESSION, ProposalInput(fields=FIELDS))
    key = proposed.operation_id
    for principal, conversation in ((OTHER, SESSION), (OWNER, "other-conversation")):
        with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_FOUND):
            operations.get(principal, conversation, key)
        with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_FOUND):
            operations.edit(principal, conversation, key, 1, FIELDS)
        with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_FOUND):
            operations.cancel(principal, conversation, key, 1)
        with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_FOUND):
            operations.for_confirmation(principal, conversation, key, 1)
    assert operations.cancel(OWNER, SESSION, key, 1).state is ProposalState.CANCELLED
    with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_PENDING):
        operations.for_confirmation(OWNER, SESSION, key, 1)


def test_expiration_is_inclusive_and_expired_operations_are_pruned():
    pets = Mock()
    pets.list_for.return_value = RegisteredPetsDirectory(1, (RegisteredPet("primary", "Dappy"),))
    now = NOW
    ttl = timedelta(minutes=5)
    operations = PendingHealthOperations(pets, clock=lambda: now, ttl=ttl)
    proposed = operations.propose(OWNER, SESSION, ProposalInput(fields=FIELDS))
    now += ttl
    with pytest.raises(ProposalError, match=ProposalErrorCode.EXPIRED):
        operations.for_confirmation(OWNER, SESSION, proposed.operation_id, 1)
    now += ttl
    operations.prune()
    with pytest.raises(ProposalError, match=ProposalErrorCode.NOT_FOUND):
        operations.get(OWNER, SESSION, proposed.operation_id)


@pytest.mark.parametrize(
    "extra",
    [
        {"owner_uid": "other-user"},
        {"petId": "other-pet"},
        {"scheduledAt": "1765454400"},
        {"scheduledAt": "2026-12-11T12:00:00"},
        {"unrecognized": "value"},
    ],
)
def test_untrusted_fields_cannot_override_the_contract(operations, extra):
    with pytest.raises(ProposalError, match=ProposalErrorCode.INVALID_RECORD):
        operations.propose(OWNER, SESSION, ProposalInput(fields={**FIELDS, **extra}))


def test_concurrent_edits_accept_only_one_expected_version(operations):
    proposed = operations.propose(OWNER, SESSION, ProposalInput(fields=FIELDS))

    def edit(subject: str) -> int | ProposalErrorCode:
        try:
            return operations.edit(
                OWNER, SESSION, proposed.operation_id, 1, {**FIELDS, "subject": subject}
            ).version
        except ProposalError as error:
            return error.code

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(edit, ("Primera revisión", "Segunda revisión")))
    assert results.count(2) == 1
    assert results.count(ProposalErrorCode.STALE_VERSION) == 1
