"""LLM provider factory and mock registry for structured output."""

from collections.abc import Callable
from typing import Any, TypeVar

from langchain_core.runnables import Runnable, RunnableLambda
from pydantic import BaseModel

from app.core.config import settings

T = TypeVar("T", bound=BaseModel)

_MOCK_REGISTRY: dict[type[BaseModel], Callable[[Any], Any]] = {}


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
        )
    if provider == "openai":
        from langchain_openai import ChatOpenAI

        return ChatOpenAI(
            model=settings.openai_model,
            api_key=settings.openai_api_key,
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

    return get_chat_model().with_structured_output(schema)


def get_embeddings_model() -> Any:
    """Return the configured Gemini embeddings model (384 dims)."""
    from langchain_google_genai import GoogleGenerativeAIEmbeddings

    return GoogleGenerativeAIEmbeddings(
        model=settings.gemini_embedding_model,
        google_api_key=settings.google_api_key,
        output_dimensionality=384,
    )
