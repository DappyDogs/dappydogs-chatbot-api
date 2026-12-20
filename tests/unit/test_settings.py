from pathlib import Path

import pytest
from pydantic import ValidationError

from dappydogs_chatbot_api.settings import Settings


@pytest.fixture(autouse=True)
def isolate_settings_from_local_dotenv(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)


def test_settings_accept_valid_values() -> None:
    settings = Settings(
        environment="development",
        service_name="chatbot-test",
        firestore_project_id=None,
    )

    assert settings.environment == "development"
    assert settings.service_name == "chatbot-test"
    assert settings.is_production is False
    assert settings.model_base_url == "https://api.openai.com/v1"
    assert settings.model_name == "gpt-6-luna"
    assert settings.model_max_output_tokens == 1_024
    assert settings.chat_daily_request_limit == 10
    assert settings.chat_daily_premium_request_limit == 100
    assert settings.chat_quota_timezone == "UTC"
    assert settings.firestore_project_id is None
    assert settings.firestore_database_id == "(default)"
    assert settings.firestore_timeout_seconds == 10.0
    assert settings.activity_timezone == "UTC"
    assert settings.openai_api_key is None


def test_settings_reads_and_masks_openai_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OPENAI_API_KEY", "test-secret")

    settings = Settings(_env_file=None)

    assert settings.openai_api_key is not None
    assert settings.openai_api_key.get_secret_value() == "test-secret"
    assert "test-secret" not in repr(settings)


def test_settings_normalizes_an_empty_openai_api_key() -> None:
    assert Settings(openai_api_key=" ", _env_file=None).openai_api_key is None


def test_settings_accepts_openai_responses_base_url() -> None:
    settings = Settings(
        model_base_url="https://api.openai.com/v1",
        model_name="gpt-6-luna",
    )

    assert settings.model_base_url == "https://api.openai.com/v1"


def test_settings_requires_https_for_openai() -> None:
    with pytest.raises(ValidationError):
        Settings(model_base_url="http://api.openai.com/v1")


@pytest.mark.parametrize("service_name", ["", "   "])
def test_settings_reject_empty_service_name(service_name: str) -> None:
    with pytest.raises(ValidationError):
        Settings(service_name=service_name)


def test_settings_reject_unknown_environment() -> None:
    with pytest.raises(ValidationError):
        Settings(environment="unknown")  # type: ignore[arg-type]


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf"), float("nan")])
def test_settings_reject_invalid_request_timeouts(timeout: float) -> None:
    with pytest.raises(ValidationError):
        Settings(request_timeout_seconds=timeout)


@pytest.mark.parametrize("value", ["", "   "])
def test_settings_reject_empty_model_identifiers(value: str) -> None:
    with pytest.raises(ValidationError):
        Settings(model_name=value)


@pytest.mark.parametrize(
    "url",
    ["localhost:11434", "ftp://localhost", "http://localhost:11434/api", "http://localhost?q=1"],
)
def test_settings_reject_invalid_model_base_url(url: str) -> None:
    with pytest.raises(ValidationError):
        Settings(model_base_url=url)


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf"), float("nan")])
def test_settings_reject_invalid_model_timeouts(timeout: float) -> None:
    with pytest.raises(ValidationError):
        Settings(model_timeout_seconds=timeout)


@pytest.mark.parametrize("max_output_tokens", [0, 16_385, True])
def test_settings_reject_invalid_model_output_limits(max_output_tokens: int) -> None:
    with pytest.raises(ValidationError):
        Settings(model_max_output_tokens=max_output_tokens)


@pytest.mark.parametrize("limit", [0, -1])
def test_settings_reject_invalid_daily_request_limits(limit: int) -> None:
    with pytest.raises(ValidationError):
        Settings(chat_daily_request_limit=limit)


def test_settings_reject_premium_limit_below_standard_limit() -> None:
    with pytest.raises(ValidationError, match="premium"):
        Settings(chat_daily_request_limit=10, chat_daily_premium_request_limit=9)


def test_settings_read_premium_limit_from_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DAPPYDOGS_CHAT_DAILY_PREMIUM_REQUEST_LIMIT", "50")

    assert Settings().chat_daily_premium_request_limit == 50


def test_settings_reject_invalid_quota_timezone() -> None:
    with pytest.raises(ValidationError):
        Settings(chat_quota_timezone="Not/A-Timezone")


def test_settings_normalizes_an_empty_optional_firestore_project() -> None:
    assert Settings(firestore_project_id="   ").firestore_project_id is None


def test_settings_rejects_an_empty_firestore_database() -> None:
    with pytest.raises(ValidationError):
        Settings(firestore_database_id="   ")


@pytest.mark.parametrize("timeout", [0.0, -1.0, float("inf"), float("nan")])
def test_settings_reject_invalid_firestore_timeouts(timeout: float) -> None:
    with pytest.raises(ValidationError):
        Settings(firestore_timeout_seconds=timeout)


def test_settings_rejects_invalid_activity_timezone() -> None:
    with pytest.raises(ValidationError):
        Settings(activity_timezone="Not/A-Timezone")
