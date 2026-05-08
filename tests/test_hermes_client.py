"""Tests for bridge/hermes_client.py — HermesClient and HermesError."""

import asyncio
import shlex
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from bridge.config import BridgeConfig
from bridge.hermes_client import HermesClient, HermesError


def _make_mock_process(returncode=0, stdout=b"", stderr=b""):
    """Helper: create a mock asyncio subprocess with given returncode and output."""
    proc = MagicMock()
    proc.returncode = returncode
    proc.communicate = AsyncMock(return_value=(stdout, stderr))
    return proc


@pytest.fixture
def config():
    return BridgeConfig()


@pytest.fixture
def client(config):
    return HermesClient(config)


# ---------------------------------------------------------------------------
# cli_path property
# ---------------------------------------------------------------------------

class TestCliPathResolution:
    def test_cli_path_expands_tilde(self):
        cfg = BridgeConfig(hermes_cli_path="~/.hermes/hermes-agent/hermes_cli/main.py")
        client = HermesClient(cfg)
        assert str(client.cli_path) != "~/.hermes/hermes-agent/hermes_cli/main.py"
        assert not str(client.cli_path).startswith("~")
        assert client.cli_path.is_absolute()

    def test_cli_path_default(self, config, client):
        path = client.cli_path
        assert isinstance(path, Path)
        assert path.is_absolute()


# ---------------------------------------------------------------------------
# is_cli_available
# ---------------------------------------------------------------------------

class TestCliAvailable:
    @pytest.mark.asyncio
    async def test_cli_not_available_nonexistent_path(self):
        cfg = BridgeConfig(hermes_cli_path="/nonexistent/path/to/hermes_cli")
        client = HermesClient(cfg)
        assert await client.is_cli_available() is False

    @pytest.mark.asyncio
    async def test_cli_not_available_non_executable(self, tmp_path):
        f = tmp_path / "not_executable"
        f.write_text("#!/bin/bash\necho hi\n")
        f.chmod(0o644)
        cfg = BridgeConfig(hermes_cli_path=str(f))
        client = HermesClient(cfg)
        assert await client.is_cli_available() is False

    @pytest.mark.asyncio
    async def test_cli_available_executable(self, tmp_path):
        f = tmp_path / "hermes_cli"
        f.write_text("#!/bin/bash\necho hi\n")
        f.chmod(0o755)
        cfg = BridgeConfig(hermes_cli_path=str(f))
        client = HermesClient(cfg)
        assert await client.is_cli_available() is True


# ---------------------------------------------------------------------------
# send_message
# ---------------------------------------------------------------------------

class TestSendMessageMocked:
    @pytest.mark.asyncio
    async def test_send_message_constructs_correct_command(self, client):
        """Verify subprocess is called with the expected command arguments."""
        mock_proc = _make_mock_process(returncode=0)
        with patch(
            "bridge.hermes_client.asyncio.create_subprocess_exec",
            AsyncMock(return_value=mock_proc),
        ) as mock_exec:
            result = await client.send_message("test-platform", "test-chat", "hello")
            assert result is True
            call_args = mock_exec.call_args[0]
            assert str(client.cli_path) in call_args[0]
            assert "message" in call_args
            assert "send" in call_args
            assert "--platform" in call_args
            assert "test-platform" in call_args
            assert "--chat-id" in call_args
            assert "test-chat" in call_args
            assert "--content" in call_args

    @pytest.mark.asyncio
    async def test_send_message_platform_weixin(self, client):
        """Verify --platform weixin flag is passed to the CLI."""
        mock_proc = _make_mock_process(returncode=0)
        with patch(
            "bridge.hermes_client.asyncio.create_subprocess_exec",
            AsyncMock(return_value=mock_proc),
        ) as mock_exec:
            await client.send_message("weixin", "chat-1", "hello weixin")
            call_args = mock_exec.call_args[0]
            idx = call_args.index("--platform")
            assert call_args[idx + 1] == "weixin"

    @pytest.mark.asyncio
    async def test_send_message_content_escaped(self, client):
        """Verify content with special characters is shell-escaped via shlex.quote."""
        mock_proc = _make_mock_process(returncode=0)
        content = "hello; rm -rf /"  # shell-injection attempt
        with patch(
            "bridge.hermes_client.asyncio.create_subprocess_exec",
            AsyncMock(return_value=mock_proc),
        ) as mock_exec:
            await client.send_message("test", "c1", content)
            call_args = mock_exec.call_args[0]
            idx = call_args.index("--content")
            actual_content = call_args[idx + 1]
            # shlex.quote wraps the content in single quotes
            assert actual_content == shlex.quote(content)

    @pytest.mark.asyncio
    async def test_send_message_returns_true_on_success(self, client):
        mock_proc = _make_mock_process(returncode=0)
        with patch(
            "bridge.hermes_client.asyncio.create_subprocess_exec",
            AsyncMock(return_value=mock_proc),
        ):
            result = await client.send_message("p", "c", "hi")
            assert result is True


class TestHermesErrorOnFailure:
    @pytest.mark.asyncio
    async def test_hermes_error_on_nonzero_returncode(self, client):
        """When CLI returns non-zero exit code, HermesError is raised."""
        mock_proc = _make_mock_process(returncode=1, stderr=b"connection refused")
        with patch(
            "bridge.hermes_client.asyncio.create_subprocess_exec",
            AsyncMock(return_value=mock_proc),
        ):
            with pytest.raises(HermesError, match="1"):
                await client.send_message("p", "c", "hi")

    @pytest.mark.asyncio
    async def test_hermes_error_on_file_not_found(self):
        """When CLI path doesn't exist, HermesError is raised."""
        cfg = BridgeConfig(hermes_cli_path="/nonexistent/hermes_cli")
        client = HermesClient(cfg)
        with patch(
            "bridge.hermes_client.asyncio.create_subprocess_exec",
            side_effect=FileNotFoundError("No such file"),
        ):
            with pytest.raises(HermesError, match="not found"):
                await client.send_message("p", "c", "hi")


# ---------------------------------------------------------------------------
# receive_messages
# ---------------------------------------------------------------------------

class TestReceiveMessages:
    @pytest.mark.asyncio
    async def test_receive_messages_returns_empty_list(self, client):
        result = await client.receive_messages()
        assert result == []
        assert isinstance(result, list)
