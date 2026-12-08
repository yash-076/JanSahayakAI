"""Shared pytest configuration for offline/mocked test runs."""

import os

os.environ.setdefault("EMBEDDINGS", "fake")


# Existing API behavior tests run as authenticated staff. Access-control tests
# exercise the actual dependency and explicitly do not use this override.
import pytest
from fastapi import Request


@pytest.fixture(autouse=True)
def authenticated_staff_for_existing_api_tests(request):
    if request.module.__name__.endswith('test_access_control'):
        yield
        return
    from app.main import app
    from app.access.service import authorize_request
    async def staff(request: Request):
        request.state.actor = {'role': 'staff'}
        yield
    app.dependency_overrides[authorize_request] = staff
    try:
        yield
    finally:
        app.dependency_overrides.pop(authorize_request, None)
