"""Sarvam speech synthesis for short Hindi and English assistant replies."""

import base64
import binascii
from functools import lru_cache

import httpx

from app.core.config import settings
from app.core.errors import AIServiceUnavailable
from app.intake.masking import mask_pii


@lru_cache(maxsize=32)
def _synthesize(text: str, language: str, model: str, speaker: str, api_key: str) -> bytes:
    """Cache successful audio in memory so replaying a reply saves credits."""
    try:
        response = httpx.post(
            "https://api.sarvam.ai/text-to-speech",
            headers={"api-subscription-key": api_key},
            json={
                "text": text,
                "language_code": language,
                "model": model,
                "speaker": speaker,
                "output_audio_codec": "wav",
            },
            timeout=30,
        )
        response.raise_for_status()
        audio = base64.b64decode(response.json()["audios"][0], validate=True)
        if not audio.startswith(b"RIFF") or audio[8:12] != b"WAVE":
            raise ValueError("Invalid WAV response")
        return audio
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 402:
            raise AIServiceUnavailable(
                "Sarvam speech credits are exhausted. You can continue reading the replies."
            ) from exc
        raise AIServiceUnavailable(
            "Spoken replies are temporarily unavailable. You can continue reading the replies."
        ) from exc
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError, binascii.Error) as exc:
        raise AIServiceUnavailable(
            "Spoken replies are temporarily unavailable. You can continue reading the replies."
        ) from exc


def synthesize(text: str, language: str) -> bytes:
    """Mask personal data before sending text to Sarvam; keep the key server-side."""
    if not settings.sarvam_api_key:
        raise AIServiceUnavailable("Spoken replies require SARVAM_API_KEY in the backend .env.")
    masked_text, _ = mask_pii(text.strip())
    return _synthesize(
        masked_text,
        "en-IN" if language == "en" else "hi-IN",
        settings.sarvam_tts_model,
        settings.sarvam_tts_speaker,
        settings.sarvam_api_key,
    )
