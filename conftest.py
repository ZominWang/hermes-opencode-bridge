"""Root conftest — shared fixtures for the entire project."""

import tempfile
from pathlib import Path

import pytest


@pytest.fixture
def temp_workdir() -> Path:
    """Create a temporary working directory that is cleaned up after the test."""
    with tempfile.TemporaryDirectory() as td:
        yield Path(td)
