"""Run a synthetic AI request from the deployed backend: python -m app.core.check_ai."""

import json
import os
from importlib.metadata import PackageNotFoundError, version

from app.core.config import settings
from app.core.errors import AIServiceUnavailable
from app.core.llm import get_structured, provider_error_reason
from app.intake.schemas import FollowUp


def main() -> int:
    """Print safe deployment diagnostics and check the intake follow-up schema."""
    packages = {}
    for name in ("langchain-core", "langchain-google-genai", "google-genai"):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            packages[name] = "not_installed"
    print(json.dumps({
        "provider": settings.llm_provider,
        "model": settings.gemini_model if settings.llm_provider == "gemini" else settings.openai_model,
        "google_api_key_configured": bool(settings.google_api_key.strip()),
        "google_api_key_has_outer_whitespace": settings.google_api_key != settings.google_api_key.strip(),
        "vertex_ai_env_enabled": os.getenv("GOOGLE_GENAI_USE_VERTEXAI", "").lower() == "true",
        "google_cloud_project_configured": bool(os.getenv("GOOGLE_CLOUD_PROJECT")),
        "packages": packages,
    }), flush=True)
    if settings.llm_provider == "mock":
        print(json.dumps({"status": "skipped", "reason": "mock_provider"}))
        return 0
    try:
        get_structured(FollowUp).invoke(
            "Check this synthetic civic complaint: A streetlight is broken. "
            "Location and urgency are unknown. Ask for the location in English."
        )
    except AIServiceUnavailable as exc:
        cause = exc.__cause__ or exc
        print(json.dumps({
            "status": "failed", "error_type": type(cause).__name__,
            "reason": provider_error_reason(cause),
        }))
        return 1
    print(json.dumps({"status": "ok", "schema": "FollowUp"}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
