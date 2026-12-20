from collections.abc import Mapping
from math import isfinite
from typing import Protocol

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.ports.subscription import SubscriptionPlan, SubscriptionSourceError

_SUBSCRIPTION_FIELD = "isSubscribed"


class _Snapshot(Protocol):
    @property
    def exists(self) -> bool: ...

    def to_dict(self) -> Mapping[str, object] | None: ...


class _DocumentReference(Protocol):
    def get(
        self, field_paths: list[str] | None = ..., *, timeout: float = ..., retry: None = ...
    ) -> _Snapshot: ...


class _CollectionReference(Protocol):
    def document(self, document_id: str) -> _DocumentReference: ...


class SubscriptionFirestoreClient(Protocol):
    def collection(self, collection_name: str) -> _CollectionReference: ...


def plan_from_subscription_flag(value: object) -> SubscriptionPlan:
    """Map the legacy `Users.isSubscribed` flag, stored as 0/1 or as a boolean."""

    if value is True or (type(value) is int and value == 1):
        return SubscriptionPlan.PREMIUM
    return SubscriptionPlan.STANDARD


class FirestoreSubscriptionPlanSource:
    """Read the subscription flag that the mobile apps keep in `Users/{uid}`.

    The flag is written by the client apps, so it only selects a usage tier and must not
    unlock anything sensitive until the subscription is validated server-side.
    """

    def __init__(self, client: SubscriptionFirestoreClient, *, timeout_seconds: float) -> None:
        if not isfinite(timeout_seconds) or timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be finite and positive")
        self._client = client
        self._timeout_seconds = timeout_seconds

    def plan_for(self, principal: AuthenticatedPrincipal) -> SubscriptionPlan:
        try:
            snapshot = (
                self._client.collection("Users")
                .document(principal.uid)
                .get([_SUBSCRIPTION_FIELD], timeout=self._timeout_seconds, retry=None)
            )
            fields = snapshot.to_dict() if snapshot.exists else None
        except Exception as error:
            raise SubscriptionSourceError("Subscription source is unavailable") from error
        if not fields:
            return SubscriptionPlan.STANDARD
        return plan_from_subscription_flag(fields.get(_SUBSCRIPTION_FIELD))
