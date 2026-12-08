"""Speech-to-text transcription via mock, Sarvam, Groq, or OpenAI."""

import math
import wave
from collections.abc import Callable
from io import BytesIO
from pathlib import Path
from typing import Any

import httpx

from app.core.config import settings
from app.core.errors import AIServiceUnavailable

_ALLOWED_EXTENSIONS = {".webm", ".opus", ".ogg", ".wav", ".mp3", ".m4a"}
_MAX_DURATION_SEC = 65.0

_MOCK_STT_FN: Callable[[bytes, str, str | None], dict[str, Any]] | None = None


def register_mock_stt(
    fn: Callable[[bytes, str, str | None], dict[str, Any]] | None,
) -> None:
    """Register a mock STT handler for tests."""
    global _MOCK_STT_FN
    _MOCK_STT_FN = fn


def _validate_audio(audio_bytes: bytes, filename: str) -> str:
    """Validate audio file extension, size, and WAV duration if applicable."""
    ext = Path(filename or "").suffix.lower()
    if ext not in _ALLOWED_EXTENSIONS:
        raise ValueError(
            f"Unsupported audio format '{ext}'. Allowed: {', '.join(sorted(_ALLOWED_EXTENSIONS))}"
        )
    if not audio_bytes:
        raise ValueError("Audio file is empty")
    if len(audio_bytes) > settings.stt_max_bytes:
        raise ValueError(
            f"Audio file exceeds max size of {settings.stt_max_bytes} bytes"
        )
    if ext == ".wav":
        try:
            with wave.open(BytesIO(audio_bytes), "rb") as wf:
                frames = wf.getnframes()
                rate = wf.getframerate()
                if rate > 0 and (frames / rate) > _MAX_DURATION_SEC:
                    raise ValueError("Audio duration exceeds 60 seconds limit")
        except wave.Error:
            pass
    return ext


def _estimate_confidence(text: str, segments: Any) -> float:
    """Estimate transcript confidence from Whisper segment avg_logprob."""
    clean = (text or "").strip()
    if len(clean) < 3:
        return 0.0
    if segments:
        probs = []
        for seg in segments:
            avg_lp = (
                seg.get("avg_logprob")
                if isinstance(seg, dict)
                else getattr(seg, "avg_logprob", None)
            )
            if avg_lp is not None:
                probs.append(min(max(math.exp(float(avg_lp)), 0.0), 1.0))
        if probs:
            return round(sum(probs) / len(probs), 4)
    return 0.5


def transcribe(
    audio_bytes: bytes,
    filename: str,
    language_hint: str | None = None,
) -> dict[str, Any]:
    """Transcribe audio bytes into {text, language, confidence}."""
    _validate_audio(audio_bytes, filename)

    provider = settings.stt_provider.lower()
    lang_arg = language_hint if language_hint in ("hi", "en") else None

    if provider == "mock":
        if _MOCK_STT_FN is not None:
            res = _MOCK_STT_FN(audio_bytes, filename, language_hint)
            text = str(res.get("text", "")).strip()
            conf = float(res.get("confidence", 0.0 if len(text) < 3 else 0.9))
            return {
                "text": text,
                "language": res.get("language", language_hint or "hi"),
                "confidence": conf,
            }
        return {
            "text": "काकादेव में सड़क पर बड़ा गड्ढा है",
            "language": language_hint or "hi",
            "confidence": 0.9,
        }

    if provider == "groq":
        from groq import Groq

        client = Groq(api_key=settings.groq_api_key)
        kwargs: dict[str, Any] = {
            "file": (filename, audio_bytes),
            "model": "whisper-large-v3",
            "response_format": "verbose_json",
        }
        if lang_arg:
            kwargs["language"] = lang_arg
        resp = client.audio.transcriptions.create(**kwargs)
        text = getattr(resp, "text", "") or ""
        segments = getattr(resp, "segments", None)
        lang = getattr(resp, "language", None) or language_hint or "auto"
        return {
            "text": text.strip(),
            "language": lang,
            "confidence": _estimate_confidence(text, segments),
        }

    if provider == "sarvam":
        if not settings.sarvam_api_key:
            raise AIServiceUnavailable("Voice transcription requires SARVAM_API_KEY in the backend .env.")
        try:
            response = httpx.post(
                "https://api.sarvam.ai/speech-to-text",
                headers={"api-subscription-key": settings.sarvam_api_key},
                files={"file": (filename, audio_bytes)},
                data={
                    "model": settings.sarvam_stt_model,
                    "mode": "transcribe",
                    "language_code": {"hi": "hi-IN", "en": "en-IN"}.get(lang_arg, "unknown"),
                },
                timeout=30,
            )
            response.raise_for_status()
            payload = response.json()
            text = str(payload.get("transcript") or "").strip()
            language = str(payload.get("language_code") or language_hint or "auto").split("-")[0]
            return {
                "text": text,
                "language": language,
                # Sarvam returns language probability, not transcript confidence.
                "confidence": _estimate_confidence(text, None),
            }
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code == 402:
                raise AIServiceUnavailable("Sarvam speech credits are exhausted. Please type your complaint.") from exc
            raise AIServiceUnavailable(
                "Voice transcription is temporarily unavailable. Please type your complaint or try again shortly."
            ) from exc
        except (httpx.HTTPError, ValueError, TypeError, AttributeError) as exc:
            raise AIServiceUnavailable(
                "Voice transcription is temporarily unavailable. Please type your complaint or try again shortly."
            ) from exc

    if provider == "openai":
        from openai import OpenAI

        client = OpenAI(api_key=settings.openai_api_key)
        kwargs = {
            "file": (filename, audio_bytes),
            "model": "whisper-1",
            "response_format": "verbose_json",
        }
        if lang_arg:
            kwargs["language"] = lang_arg
        resp = client.audio.transcriptions.create(**kwargs)
        text = getattr(resp, "text", "") or ""
        segments = getattr(resp, "segments", None)
        lang = getattr(resp, "language", None) or language_hint or "auto"
        return {
            "text": text.strip(),
            "language": lang,
            "confidence": _estimate_confidence(text, segments),
        }

    raise ValueError(f"Unsupported STT_PROVIDER: {provider}")
