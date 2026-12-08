"""Shared pytest configuration for offline/mocked test runs."""

import os

os.environ.setdefault("EMBEDDINGS", "fake")
