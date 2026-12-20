from collections.abc import Mapping

import pytest

from dappydogs_chatbot_api.adapters.subscriptions import (
    FirestoreSubscriptionPlanSource,
    plan_from_subscription_flag,
)
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.ports.subscription import SubscriptionPlan, SubscriptionSourceError

PRINCIPAL = AuthenticatedPrincipal(uid="user-1", app_id="test-app")


class Snapshot:
    def __init__(self, fields: Mapping[str, object] | None) -> None:
        self._fields = fields

    @property
    def exists(self) -> bool:
        return self._fields is not None

    def to_dict(self) -> Mapping[str, object] | None:
        return self._fields


class Document:
    def __init__(self, client: Client, document_id: str) -> None:
        self._client = client
        self._document_id = document_id

    def get(
        self, field_paths: list[str] | None = None, *, timeout: float = 0, retry: None = None
    ) -> Snapshot:
        self._client.requests.append((self._document_id, field_paths, timeout, retry))
        if self._client.error is not None:
            raise self._client.error
        return Snapshot(self._client.fields)


class Collection:
    def __init__(self, client: Client) -> None:
        self._client = client

    def document(self, document_id: str) -> Document:
        return Document(self._client, document_id)


class Client:
    def __init__(self, fields: Mapping[str, object] | None) -> None:
        self.fields = fields
        self.error: Exception | None = None
        self.collections: list[str] = []
        self.requests: list[tuple[str, list[str] | None, float, None]] = []

    def collection(self, collection_name: str) -> Collection:
        self.collections.append(collection_name)
        return Collection(self)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (1, SubscriptionPlan.PREMIUM),
        (True, SubscriptionPlan.PREMIUM),
        (0, SubscriptionPlan.STANDARD),
        (False, SubscriptionPlan.STANDARD),
        (None, SubscriptionPlan.STANDARD),
        (2, SubscriptionPlan.STANDARD),
        ("1", SubscriptionPlan.STANDARD),
        (1.0, SubscriptionPlan.STANDARD),
    ],
)
def test_subscription_flag_mapping(value: object, expected: SubscriptionPlan) -> None:
    assert plan_from_subscription_flag(value) is expected


def test_reads_only_the_subscription_field_of_the_authenticated_user() -> None:
    client = Client({"isSubscribed": 1})
    source = FirestoreSubscriptionPlanSource(client, timeout_seconds=2)

    assert source.plan_for(PRINCIPAL) is SubscriptionPlan.PREMIUM
    assert client.collections == ["Users"]
    assert client.requests == [("user-1", ["isSubscribed"], 2, None)]


@pytest.mark.parametrize("fields", [None, {}, {"isSubscribed": 0}])
def test_missing_user_or_flag_is_standard(fields: Mapping[str, object] | None) -> None:
    source = FirestoreSubscriptionPlanSource(Client(fields), timeout_seconds=2)

    assert source.plan_for(PRINCIPAL) is SubscriptionPlan.STANDARD


def test_source_errors_are_wrapped_without_details() -> None:
    client = Client({"isSubscribed": 1})
    client.error = RuntimeError("secret detail")
    source = FirestoreSubscriptionPlanSource(client, timeout_seconds=2)

    with pytest.raises(SubscriptionSourceError) as error:
        source.plan_for(PRINCIPAL)
    assert "secret" not in str(error.value)


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_rejects_invalid_timeouts(timeout: float) -> None:
    with pytest.raises(ValueError):
        FirestoreSubscriptionPlanSource(Client({}), timeout_seconds=timeout)
