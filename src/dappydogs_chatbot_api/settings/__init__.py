from functools import lru_cache
from math import isfinite
from typing import Literal
from urllib.parse import urlparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import AliasChoices, Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_prefix="DAPPYDOGS_",
        extra="forbid",
        frozen=True,
        populate_by_name=True,
    )

    environment: Literal["local", "development", "staging", "production"] = "local"
    service_name: str = "dappydogs-chatbot-api"
    max_request_body_bytes: int = 1_048_576
    request_timeout_seconds: float = 30.0
    model_base_url: str = "https://api.openai.com/v1"
    model_name: str = "gpt-6-luna"
    model_timeout_seconds: float = 120.0
    model_max_output_tokens: int = 1_024
    openai_api_key: SecretStr | None = Field(
        default=None,
        validation_alias=AliasChoices("OPENAI_API_KEY", "openai_api_key"),
    )
    chat_daily_request_limit: int = 10
    chat_daily_premium_request_limit: int = 100
    chat_quota_timezone: str = "UTC"
    firestore_project_id: str | None = None
    firestore_database_id: str = "(default)"
    firestore_timeout_seconds: float = 10.0
    api_health_writes_enabled: bool = False
    api_metrics_key: SecretStr | None = None
    api_metrics_operators: frozenset[str] = frozenset()
    activity_timezone: str = "UTC"

    @field_validator("service_name")
    @classmethod
    def validate_service_name(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("service_name cannot be empty")
        return value

    @field_validator("max_request_body_bytes")
    @classmethod
    def validate_max_request_body_bytes(cls, value: int) -> int:
        if value <= 0:
            raise ValueError("max_request_body_bytes must be positive")
        return value

    @field_validator("request_timeout_seconds")
    @classmethod
    def validate_request_timeout_seconds(cls, value: float) -> float:
        if not isfinite(value) or value <= 0:
            raise ValueError("request_timeout_seconds must be finite and positive")
        return value

    @field_validator("model_name")
    @classmethod
    def validate_model_identifier(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("model identifiers cannot be empty")
        return normalized

    @field_validator("model_base_url")
    @classmethod
    def validate_model_base_url(cls, value: str) -> str:
        normalized = value.rstrip("/")
        parsed = urlparse(normalized)
        if parsed.scheme != "https" or not parsed.netloc:
            raise ValueError("model_base_url must be an absolute HTTPS URL")
        if parsed.params or parsed.query or parsed.fragment:
            raise ValueError("model_base_url cannot contain parameters, a query, or a fragment")
        return normalized

    @field_validator("openai_api_key", mode="before")
    @classmethod
    def normalize_optional_openai_api_key(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return value

    @field_validator("model_timeout_seconds")
    @classmethod
    def validate_model_timeout_seconds(cls, value: float) -> float:
        if not isfinite(value) or value <= 0:
            raise ValueError("model_timeout_seconds must be finite and positive")
        return value

    @field_validator("model_max_output_tokens", mode="before")
    @classmethod
    def validate_model_max_output_tokens(cls, value: object) -> object:
        if isinstance(value, bool):
            raise ValueError("model_max_output_tokens must be between 1 and 16384")
        return value

    @field_validator("model_max_output_tokens")
    @classmethod
    def validate_model_max_output_tokens_range(cls, value: int) -> int:
        if not 1 <= value <= 16_384:
            raise ValueError("model_max_output_tokens must be between 1 and 16384")
        return value

    @field_validator("chat_daily_request_limit")
    @classmethod
    def validate_chat_daily_request_limit(cls, value: int) -> int:
        if value < 1:
            raise ValueError("chat_daily_request_limit must be positive")
        return value

    @model_validator(mode="after")
    def validate_chat_daily_premium_request_limit(self) -> Settings:
        if self.chat_daily_premium_request_limit < self.chat_daily_request_limit:
            raise ValueError(
                "chat_daily_premium_request_limit cannot be lower than chat_daily_request_limit"
            )
        return self

    @field_validator("chat_quota_timezone")
    @classmethod
    def validate_chat_quota_timezone(cls, value: str) -> str:
        return _validate_timezone(value, "chat_quota_timezone")

    @field_validator("firestore_project_id", mode="before")
    @classmethod
    def normalize_optional_firestore_project(cls, value: object) -> object:
        if isinstance(value, str):
            normalized = value.strip()
            return normalized or None
        return value

    @field_validator("firestore_database_id")
    @classmethod
    def validate_firestore_database_id(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("firestore_database_id cannot be empty")
        return normalized

    @field_validator("firestore_timeout_seconds")
    @classmethod
    def validate_firestore_timeout_seconds(cls, value: float) -> float:
        if not isfinite(value) or value <= 0:
            raise ValueError("firestore_timeout_seconds must be finite and positive")
        return value

    @field_validator("activity_timezone")
    @classmethod
    def validate_activity_timezone(cls, value: str) -> str:
        return _validate_timezone(value, "activity_timezone")

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()


def _validate_timezone(value: str, field_name: str) -> str:
    normalized = value.strip()
    if normalized == "UTC":
        return normalized
    try:
        ZoneInfo(normalized)
    except ZoneInfoNotFoundError as error:
        raise ValueError(f"{field_name} must be a valid IANA timezone") from error
    return normalized


__all__ = ["Settings", "get_settings"]
