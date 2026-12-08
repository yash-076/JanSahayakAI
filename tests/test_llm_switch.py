"""Tests for LLM provider switching and FastAPI health endpoint."""

from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core.config import settings
from app.core.llm import get_structured, register_mock
from app.main import app


class SampleClassification(BaseModel):
    category: str
    confidence: float


def test_mock_structured_output(monkeypatch) -> None:
    """Mock provider returns a validated Pydantic object from registered handler."""
    monkeypatch.setattr(settings, "llm_provider", "mock")
    register_mock(
        SampleClassification,
        lambda payload: SampleClassification(
            category="pothole",
            confidence=0.92,
        ),
    )

    runnable = get_structured(SampleClassification)
    result = runnable.invoke({"text": "Big pothole near station road"})

    assert isinstance(result, SampleClassification)
    assert result.category == "pothole"
    assert result.confidence == 0.92


def test_health_endpoint(monkeypatch) -> None:
    """GET /health returns status ok and the configured llm_provider."""
    monkeypatch.setattr(settings, "llm_provider", "mock")
    client = TestClient(app)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "llm_provider": "mock"}
