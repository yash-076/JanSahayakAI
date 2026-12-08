"""LLM provider factory and mock registry for structured output."""

from collections.abc import Callable
import logging
from typing import Any, TypeVar

from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from app.core.config import settings
from app.core.errors import AIServiceUnavailable

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

_MOCK_REGISTRY: dict[type[BaseModel], Callable[[Any], Any]] = {}


def provider_error_reason(exc: Exception) -> str:
    """Classify upstream failures without returning provider text or request data."""
    current: BaseException | None = exc
    seen: set[int] = set()
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        message = str(current).lower()
        for markers, reason in (
            (("user location is not supported", "unsupported country", "unsupported region"), "unsupported_server_region"),
            (("free tier is not available", "free tier unavailable", "billing"), "billing_or_free_tier_restriction"),
            (("api key not valid", "api_key_invalid", "api key expired", "api key was reported as leaked"), "invalid_api_key"),
            (("api_key_ip_address_blocked", "api_key_http_referrer_blocked", "api_key_service_blocked"), "api_key_restriction"),
            (("response_schema", "response_json_schema", "json_schema", "function_declarations"), "structured_output_rejected"),
            (("model is not found", "not found for api version", "not supported for generatecontent"), "model_unavailable"),
            (("resource_exhausted", "quota exceeded", "rate limit"), "quota_or_rate_limit"),
            (("permission_denied", "permission denied"), "permission_denied"),
        ):
            if any(marker in message for marker in markers):
                return reason
        current = current.__cause__ or current.__context__
    return "unclassified_provider_error"


def register_mock(schema: type[T], fn: Callable[[Any], T | dict[str, Any]]) -> None:
    """Register a mock handler for a Pydantic output schema."""
    _MOCK_REGISTRY[schema] = fn


def get_chat_model() -> Any:
    """Return the configured LangChain chat model for real providers."""
    provider = settings.llm_provider.lower()
    if provider == "gemini":
        from langchain_google_genai import ChatGoogleGenerativeAI

        return ChatGoogleGenerativeAI(
            model=settings.gemini_model,
            google_api_key=settings.google_api_key,
            timeout=30,
            max_retries=2,
        )
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.openai_api_key,
            timeout=30,
            max_retries=1,
        )
    raise ValueError(
        f"Unsupported chat model provider '{provider}'. Expected 'gemini' or 'openai'."
    )


def get_structured(schema: type[T]) -> Runnable[Any, T]:
    """Return a runnable that produces a validated Pydantic object of type `schema`."""
    provider = settings.llm_provider.lower()
    if provider == "mock":
        fn = _MOCK_REGISTRY.get(schema)
        if fn is None:
            raise KeyError(
                f"No mock registered for {schema.__name__}. Call register_mock() first."
            )

        def _invoke(inp: Any) -> T:
            result = fn(inp)
            if isinstance(result, schema):
                return result
            return schema.model_validate(result)

        return RunnableLambda(_invoke)

    def _invoke_provider(inp: Any) -> T:
        try:
            result = get_chat_model().with_structured_output(schema).invoke(inp)
            if isinstance(result, schema):
                return result
            return schema.model_validate(result)
        except Exception as exc:
            # Provider exception text can contain request data or credentials.
            logger.warning(
                "AI request failed: %s provider=%s schema=%s reason=%s",
                type(exc).__name__, provider, schema.__name__, provider_error_reason(exc),
            )
            raise AIServiceUnavailable(
                "The AI service is temporarily unavailable. Please try again shortly."
            ) from exc

    return RunnableLambda(_invoke_provider)


def get_embeddings_model() -> Any:
    """Return the configured Gemini embeddings model (384 dims)."""
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    return GoogleGenerativeAIEmbeddings(
        model=settings.gemini_embedding_model,
        google_api_key=settings.google_api_key,
        output_dimensionality=384,
    )
