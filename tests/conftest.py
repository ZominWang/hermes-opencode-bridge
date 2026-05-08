"""Shared test fixtures for the bridge package."""

import pytest


@pytest.fixture
def mock_tmux_session() -> str:
    """Return a predictable tmux session name for testing."""
    return "hermes-test-session"
