from unittest.mock import Mock

from fastapi.testclient import TestClient

from dappydogs_chatbot_api.api.app import create_app
from dappydogs_chatbot_api.application.authentication import AuthenticateRequest
from dappydogs_chatbot_api.application.confirm_health import HealthConfirmation
from dappydogs_chatbot_api.domain.authentication import AuthenticatedPrincipal
from dappydogs_chatbot_api.settings import Settings


def test_confirmation_endpoint_requires_auth_and_rejects_replacement_data() -> None:
    principal = AuthenticatedPrincipal(uid="verified-user", app_id="test")
    authenticator = Mock(spec=AuthenticateRequest)
    authenticator.execute.return_value = principal
    confirmer = Mock()
    confirmer.confirm.return_value = HealthConfirmation("a" * 32, replayed=False)
    app = create_app(Settings(_env_file=None), authenticator, health_confirmer=confirmer)
    path = "/v1/health-records/confirm"
    body = {
        "operation_id": "a" * 32,
        "conversation_id": "conversation",
        "version": 1,
        "idempotency_key": "test-key-for-confirmation",
    }
    headers = {"Authorization": "Bearer test", "X-Firebase-AppCheck": "test"}
    with TestClient(app) as client:
        assert client.post(path, json=body).status_code == 401
        assert (
            client.post(path, headers=headers, json={**body, "subject": "Changed"}).status_code
            == 422
        )
        confirmer.confirm.assert_not_called()
        response = client.post(path, headers=headers, json=body)
    assert response.status_code == 200
    assert response.json() == {"record_id": "a" * 32, "replayed": False}
    assert confirmer.confirm.call_args.args[0] == principal
