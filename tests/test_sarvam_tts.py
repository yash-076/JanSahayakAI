"""Speech endpoint validation, privacy, caching, and provider failures."""

import base64
from io import BytesIO
import wave

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.intake.tts import _synthesize
from app.main import app


@pytest.fixture
def speech_setup(monkeypatch):
    monkeypatch.setattr(settings, "sarvam_api_key", "test-secret")
    _synthesize.cache_clear()
    yield
    _synthesize.cache_clear()


@pytest.mark.parametrize("language,code", [("hi", "hi-IN"), ("en", "en-IN"), ("hinglish", "hi-IN"), ("bhojpuri", "hi-IN")])
def test_audio_response_masks_pii_and_caches(monkeypatch, speech_setup, language, code):
    buffer = BytesIO()
    with wave.open(buffer, "wb") as audio:
        audio.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        audio.writeframes(b"\x00\x00" * 100)
    wav = buffer.getvalue()
    calls = []

    def post(url, **kwargs):
        calls.append(kwargs)
        assert kwargs["headers"]["api-subscription-key"] == "test-secret"
        assert kwargs["json"]["language_code"] == code
        assert "9876543210" not in kwargs["json"]["text"]
        assert "<PHONE>" in kwargs["json"]["text"]
        return httpx.Response(200, json={"audios": [base64.b64encode(wav).decode()]}, request=httpx.Request("POST", url))

    monkeypatch.setattr("app.intake.tts.httpx.post", post)
    client = TestClient(app)
    for _ in range(2):
        response = client.post("/speech/synthesize", json={"text": "Call 9876543210", "language": language})
        assert response.status_code == 200
        assert response.headers["content-type"] == "audio/wav"
        assert response.headers["cache-control"] == "no-store"
        assert response.content == wav
    assert len(calls) == 1


@pytest.mark.parametrize("status", [402, 403, 429, 503])
def test_speech_outage_is_readable(monkeypatch, speech_setup, status):
    def post(url, **kwargs):
        return httpx.Response(status, text="private upstream error", request=httpx.Request("POST", url))

    monkeypatch.setattr("app.intake.tts.httpx.post", post)
    response = TestClient(app).post(
        "/speech/synthesize", json={"text": "Please share your location", "language": "en"},
        headers={"Origin": settings.cors_origin_list[0]},
    )
    assert response.status_code == 503
    assert response.headers["access-control-allow-origin"] == settings.cors_origin_list[0]
    assert "private" not in response.text
    if status == 402:
        assert "credits are exhausted" in response.json()["detail"]


@pytest.mark.parametrize("text,language", [("", "hi"), ("   ", "en"), ("x" * 2501, "en"), ("Hello", "fr")])
def test_invalid_speech_input_does_not_call_provider(monkeypatch, speech_setup, text, language):
    def unexpected_call(*args, **kwargs):
        pytest.fail("Invalid requests must not consume credits")

    monkeypatch.setattr("app.intake.tts.httpx.post", unexpected_call)
    response = TestClient(app).post("/speech/synthesize", json={"text": text, "language": language})
    assert response.status_code == 422
