from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field

from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal


class ConfirmHealthCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, strict=True)

    conversation_id: str = Field(pattern=r"^[A-Za-z0-9_-]{1,128}$")
    operation_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    version: int = Field(ge=1)
    idempotency_key: str = Field(pattern=r"^[A-Za-z0-9:_-]{16,128}$")


@dataclass(frozen=True, slots=True)
class HealthConfirmation:
    record_id: str
    replayed: bool


class ConfirmHealth(Protocol):
    def confirm(
        self, principal: AuthenticatedPrincipal, command: ConfirmHealthCommand
    ) -> HealthConfirmation: ...
