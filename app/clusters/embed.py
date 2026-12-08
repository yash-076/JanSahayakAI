"""Multilingual text embeddings (384 dims) using gemini-embedding-001 with fake test mode."""

import hashlib
import math
import os
from collections.abc import Callable

from app.core.config import settings
from app.core.errors import AIServiceUnavailable
from app.core.llm import get_embeddings_model

_EMBEDDER = None
_FAKE_EMBEDDER_FN: Callable[[str], list[float]] | None = None

EMBEDDING_DIM = 384


def register_fake_embedder(fn: Callable[[str], list[float]] | None) -> None:
    """Register a custom fake embedder function for deterministic tests."""
    global _FAKE_EMBEDDER_FN
    _FAKE_EMBEDDER_FN = fn


def _default_fake_embed(text: str) -> list[float]:
    """Produce a deterministic 384-dim unit vector from text hash."""
    digest = hashlib.sha256(text.encode("utf-8")).digest()
    vec = [((digest[i % len(digest)] / 255.0) * 2.0 - 1.0) for i in range(EMBEDDING_DIM)]
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _get_embedder():
    """Lazily load the Gemini embeddings model once per process."""
    global _EMBEDDER
    if _EMBEDDER is None:
        _EMBEDDER = get_embeddings_model()
    return _EMBEDDER


def embed_text(text: str) -> list[float]:
    """Return a 384-dimensional embedding vector for `text`."""
    mode = os.getenv("EMBEDDINGS", settings.embeddings_mode).lower()
    if mode == "fake":
        if _FAKE_EMBEDDER_FN is not None:
            return _FAKE_EMBEDDER_FN(text)
        return _default_fake_embed(text)
    try:
        return _get_embedder().embed_query(text)
    except Exception as exc:
        raise AIServiceUnavailable(
            "The AI embedding service is temporarily unavailable. Please try again shortly."
        ) from exc


def format_vector(vec: list[float]) -> str:
    """Format a float list as a pgvector literal string."""
    return "[" + ",".join(f"{v:.8f}" for v in vec) + "]"
