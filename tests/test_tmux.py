"""Tests for bridge/tmux.py — TmuxManager with real tmux.

All tests use ephemeral sessions named ``bridge-test-*`` and clean up
after themselves.
"""

import asyncio
import uuid
from pathlib import Path

import pytest

from bridge.tmux import TmuxManager, TmuxError, _clean_stale_sockets


def _unique_name(prefix: str = "bridge-test") -> str:
    """Generate a unique tmux session name for a test."""
    return f"{prefix}-{uuid.uuid4().hex[:8]}"


@pytest.fixture
def session_name() -> str:
    return _unique_name()


@pytest.fixture
def mgr(session_name: str) -> TmuxManager:
    return TmuxManager(session_name)


@pytest.fixture(autouse=True)
async def _cleanup_test_session(mgr: TmuxManager) -> None:  # pyright: ignore[reportUnusedFunction]
    """Ensure the test session is killed after every test."""
    yield
    try:
        await mgr.kill_session()
    except TmuxError:
        pass


class TestSessionCreateAndExists:
    async def test_session_create_and_exists(self, mgr: TmuxManager) -> None:
        await mgr.create_session(opencode_cmd="bash")
        assert await mgr.session_exists() is True
        await mgr.kill_session()
        assert await mgr.session_exists() is False


class TestSendKeysAndCapture:
    async def test_send_keys_and_capture(self, mgr: TmuxManager) -> None:
        await mgr.create_session(opencode_cmd="bash")
        await asyncio.sleep(1)
        await mgr.send_keys("echo HELLO_TMUX_TEST")
        await asyncio.sleep(1)
        output = await mgr.capture_pane()
        assert "HELLO_TMUX_TEST" in output


class TestKillSession:
    async def test_kill_session(self, mgr: TmuxManager) -> None:
        await mgr.create_session(opencode_cmd="bash")
        assert await mgr.session_exists() is True
        await mgr.kill_session()
        assert await mgr.session_exists() is False


class TestServerAlive:
    async def test_server_alive(self) -> None:
        mgr = TmuxManager("bridge-test-alive")
        assert await mgr.is_server_alive() is True


class TestHealthCheck:
    async def test_health_check(self, mgr: TmuxManager) -> None:
        await mgr.create_session(opencode_cmd="bash")
        result = await mgr.session_health_check()
        assert isinstance(result, dict)
        assert set(result.keys()) == {"exists", "server_alive", "pane_lines", "pane_sample"}
        assert result["exists"] is True
        assert result["server_alive"] is True
        assert result["pane_lines"] > 0
        assert len(result["pane_sample"]) > 0


class TestCreateSessionSetsUpShell:
    async def test_create_session_sets_up_opencode(self, mgr: TmuxManager) -> None:
        await mgr.create_session(opencode_cmd="bash")
        await asyncio.sleep(1)
        output = await mgr.capture_pane()
        assert any(indicator in output for indicator in ("bash", "$", "#", "wzm"))


class TestStaleSocketRecovery:
    async def test_stale_socket_recovery(self, mgr: TmuxManager) -> None:
        stale_dir = Path("/tmp/tmux-bridge-stale-test")
        stale_dir.mkdir(exist_ok=True)
        (stale_dir / "fake_socket").touch()
        try:
            _clean_stale_sockets()
            assert not stale_dir.exists(), "stale directory should be cleaned"
        finally:
            if stale_dir.exists():
                import shutil
                shutil.rmtree(stale_dir)
        await mgr.create_session(opencode_cmd="bash")
        assert await mgr.session_exists() is True


class TestMultiLineOutput:
    async def test_multi_line_output(self, mgr: TmuxManager) -> None:
        await mgr.create_session(opencode_cmd="bash")
        await asyncio.sleep(1)
        await mgr.send_keys("echo LINE1 && echo LINE2")
        await asyncio.sleep(1)
        output = await mgr.capture_pane()
        assert "LINE1" in output
        assert "LINE2" in output


class TestSendKeysSpecialChars:
    async def test_send_keys_special_chars(self, mgr: TmuxManager) -> None:
        await mgr.create_session(opencode_cmd="bash")
        await asyncio.sleep(1)
        special_msg = 'Hello "world" it\'s a test $HOME & done!'
        await mgr.send_keys(f"echo {special_msg}")
        await asyncio.sleep(1)
        output = await mgr.capture_pane()
        assert "Hello" in output
        assert "world" in output
        assert "test" in output
        assert "done" in output
