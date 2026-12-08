"""Sarvam transcription contract and outage handling without external requests."""

import httpx
import pytest

from app.core.config import settings
from app.core.errors import AIServiceUnavailable
from app.intake.stt import transcribe


def test_sarvam_transcription(monkeypatch):
    monkeypatch.setattr(settings, "stt_provider", "sarvam")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")

    def post(url, **kwargs):
        assert url == "https://api.sarvam.ai/speech-to-text"
        assert kwargs["headers"]["api-subscription-key"] == "test-key"
        assert kwargs["data"]["language_code"] == "hi-IN"
        assert kwargs["files"]["file"] == ("complaint.webm", b"audio")
        return httpx.Response(200, json={"transcript": " पानी नहीं आ रहा है ", "language_code": "hi-IN"}, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.intake.stt.httpx.post", post)
    assert transcribe(b"audio", "complaint.webm", "hi") == {
        "text": "पानी नहीं आ रहा है", "language": "hi", "confidence": 0.5,
    }


def test_sarvam_outage(monkeypatch):
    monkeypatch.setattr(settings, "stt_provider", "sarvam")
    monkeypatch.setattr(settings, "sarvam_api_key", "test-key")

    def post(url, **kwargs):
        return httpx.Response(503, text="sensitive provider details", request=httpx.Request("POST", url))

    monkeypatch.setattr("app.intake.stt.httpx.post", post)
    with pytest.raises(AIServiceUnavailable, match="Please type your complaint") as error:
        transcribe(b"audio", "complaint.webm")
    assert "sensitive" not in str(error.value)
