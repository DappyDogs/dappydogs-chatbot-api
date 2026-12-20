from enum import StrEnum
from typing import Protocol

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal


class SubscriptionPlan(StrEnum):
    STANDARD = "standard"
    PREMIUM = "premium"


class SubscriptionPlanSource(Protocol):
    def plan_for(self, principal: AuthenticatedPrincipal) -> SubscriptionPlan: ...


class SubscriptionSourceError(Exception):
    """Signal an unavailable subscription source without exposing source details."""
