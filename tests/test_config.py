"""Tests for bridge/config.py — BridgeConfig pydantic model."""

import os
import json
import tempfile
from unittest import mock

import pytest
from pydantic import ValidationError

from bridge.config import BridgeConfig, config_from_env


class TestDefaultConfig:
    """test_default_config: BridgeConfig() has correct defaults."""

    def test_default_config(self):
        cfg = BridgeConfig()
        assert cfg.tmux_session == "opencode"
        assert cfg.opencode_cmd == "opencode"
        assert cfg.workdir is None
        assert cfg.hermes_cli_path == "~/.hermes/hermes-agent/hermes_cli/main.py"
        assert cfg.webhook_port == 8699
        assert cfg.poll_interval == 2.0
        assert cfg.message_timeout == 300
        assert cfg.max_queue_size == 100
        assert cfg.max_clarification_rounds == 5
        assert cfg.session_timeout == 600


class TestEnvOverride:
    """test_env_override: BRIDGE_* env vars override defaults."""

    def test_env_override(self, monkeypatch):
        monkeypatch.setenv("BRIDGE_TMUX_SESSION", "test-session")
        monkeypatch.setenv("BRIDGE_OPENCODE_CMD", "my-opencode")
        monkeypatch.setenv("BRIDGE_WORKDIR", "/tmp/work")
        monkeypatch.setenv("BRIDGE_WEBHOOK_PORT", "9999")
        monkeypatch.setenv("BRIDGE_POLL_INTERVAL", "5.5")
        monkeypatch.setenv("BRIDGE_MESSAGE_TIMEOUT", "600")
        monkeypatch.setenv("BRIDGE_MAX_QUEUE_SIZE", "50")
        monkeypatch.setenv("BRIDGE_MAX_CLARIFICATION_ROUNDS", "3")
        monkeypatch.setenv("BRIDGE_SESSION_TIMEOUT", "900")

        cfg = config_from_env()
        assert cfg.tmux_session == "test-session"
        assert cfg.opencode_cmd == "my-opencode"
        assert cfg.workdir == "/tmp/work"
        assert cfg.webhook_port == 9999
        assert cfg.poll_interval == 5.5
        assert cfg.message_timeout == 600
        assert cfg.max_queue_size == 50
        assert cfg.max_clarification_rounds == 3
        assert cfg.session_timeout == 900


class TestInvalidConfig:
    """test_invalid_config: poll_interval <= 0 raises ValidationError."""

    def test_poll_interval_negative(self):
        with pytest.raises(ValidationError):
            BridgeConfig(poll_interval=-1)

    def test_poll_interval_zero(self):
        with pytest.raises(ValidationError):
            BridgeConfig(poll_interval=0)

    def test_message_timeout_negative(self):
        with pytest.raises(ValidationError):
            BridgeConfig(message_timeout=-10)

    def test_message_timeout_zero(self):
        with pytest.raises(ValidationError):
            BridgeConfig(message_timeout=0)

    def test_max_queue_size_negative(self):
        with pytest.raises(ValidationError):
            BridgeConfig(max_queue_size=-1)

    def test_max_queue_size_zero(self):
        with pytest.raises(ValidationError):
            BridgeConfig(max_queue_size=0)


class TestPartialOverride:
    """Partial env override keeps defaults for unset vars."""

    def test_partial_override(self, monkeypatch):
        monkeypatch.setenv("BRIDGE_TMUX_SESSION", "partial")
        cfg = config_from_env()
        assert cfg.tmux_session == "partial"
        assert cfg.webhook_port == 8699
        assert cfg.poll_interval == 2.0
        assert cfg.max_queue_size == 100
