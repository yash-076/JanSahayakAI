"""Regression tests for provider failures and browser-visible error responses."""

from contextlib import contextmanager

import pytest
from fastapi.testclient import TestClient
from langchain_core.runnables import RunnableLambda

from app.core.config import settings
from app.core.errors import AIServiceUnavailable
from app.core.llm import get_structured, provider_error_reason
from app.intake.schemas import FollowUp
from app.main import app


def test_provider_failure_is_redacted(monkeypatch, caplog):
    """Provider errors become a service error without leaking provider content."""
    monkeypatch.setattr(settings, "llm_provider", "gemini")

    class BrokenModel:
        def with_structured_output(self, schema):
            def fail(payload):
                raise TimeoutError("sensitive upstream request")
            return RunnableLambda(fail)

    monkeypatch.setattr("app.core.llm.get_chat_model", lambda: BrokenModel())
    with pytest.raises(AIServiceUnavailable) as error:
        get_structured(FollowUp).invoke("masked complaint")
    assert "temporarily unavailable" in str(error.value)
    assert "sensitive" not in str(error.value)
    assert "sensitive upstream request" not in caplog.text
    assert "reason=unclassified_provider_error" in caplog.text


@pytest.mark.parametrize("message,reason", [
    ("400 FAILED_PRECONDITION: User location is not supported for the API use.", "unsupported_server_region"),
    ("Free tier is not available in your country. Enable billing.", "billing_or_free_tier_restriction"),
    ("API key not valid. Please pass a valid API key.", "invalid_api_key"),
    ("API_KEY_IP_ADDRESS_BLOCKED", "api_key_restriction"),
    ("Invalid GenerateContentRequest.generation_config.response_schema", "structured_output_rejected"),
    ("Model is not found for API version v1beta", "model_unavailable"),
    ("429 RESOURCE_EXHAUSTED", "quota_or_rate_limit"),
    ("private unknown content", "unclassified_provider_error"),
])
def test_provider_error_reason(message, reason):
    assert provider_error_reason(ValueError(message)) == reason


def test_provider_error_reason_checks_wrapped_cause():
    error = RuntimeError("provider wrapper")
    error.__cause__ = ValueError("User location is not supported for the API use.")
    assert provider_error_reason(error) == "unsupported_server_region"


def test_ai_diagnostic_failure_is_redacted(monkeypatch, capsys):
    from app.core import check_ai

    def fail(_):
        try:
            raise ValueError("User location is not supported for the API use. secret-key")
        except ValueError as exc:
            raise AIServiceUnavailable("Unavailable") from exc

    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "google_api_key", "secret-key")
    monkeypatch.setattr(check_ai, "get_structured", lambda _: RunnableLambda(fail))
    assert check_ai.main() == 1
    output = capsys.readouterr().out
    assert "unsupported_server_region" in output
    assert "secret-key" not in output


@pytest.mark.parametrize(
    "error,status,message",
    [
        (AIServiceUnavailable("AI service temporarily unavailable"), 503, "AI service temporarily unavailable"),
        (RuntimeError("sensitive database details"), 500, "The server could not complete this request. Please try again shortly."),
    ],
)
def test_submission_errors_include_cors(monkeypatch, error, status, message):
    """A failed POST remains readable by fetch after a successful preflight."""
    @contextmanager
    def fake_conn():
        yield object()

    def fail(*args, **kwargs):
        raise error

    monkeypatch.setattr("app.intake.router.get_conn", fake_conn)
    monkeypatch.setattr("app.intake.router.start_session", fail)
    origin = settings.cors_origin_list[0]
    with TestClient(app) as client:
        preflight = client.options(
            "/intake/start",
            headers={"Origin": origin, "Access-Control-Request-Method": "POST", "Access-Control-Request-Headers": "content-type"},
        )
        assert preflight.status_code == 200
        response = client.post("/intake/start", json={"text": "no water"}, headers={"Origin": origin})
    assert response.status_code == status
    assert response.headers["access-control-allow-origin"] == origin
    assert response.json() == {"detail": message}
    if status == 503:
        assert response.headers["retry-after"] == "10"
