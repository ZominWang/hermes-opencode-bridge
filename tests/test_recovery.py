"""Tests for bridge/recovery.py — RecoveryManager with mocked tmux and asyncio.sleep."""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from bridge.config import BridgeConfig
from bridge.recovery import RecoveryManager, RecoveryError
from bridge.state_machine import BridgeStateMachine
from bridge.tmux import TmuxManager
from bridge.types import BridgeState


@pytest.fixture
def config() -> BridgeConfig:
    return BridgeConfig(tmux_session="opencode", opencode_cmd="bash", workdir="/tmp")


@pytest.fixture
def state_machine() -> BridgeStateMachine:
    return BridgeStateMachine(initial_state=BridgeState.IDLE)


@pytest.fixture
def tmux_mock() -> MagicMock:
    tmux = MagicMock(spec=TmuxManager)
    tmux.session_name = "opencode"
    tmux.is_server_alive = AsyncMock()
    tmux.session_exists = AsyncMock()
    tmux.capture_pane = AsyncMock()
    tmux.create_session = AsyncMock()
    return tmux


@pytest.fixture
def healthy_mocks(tmux_mock: MagicMock) -> MagicMock:
    tmux_mock.is_server_alive.return_value = True
    tmux_mock.session_exists.return_value = True
    tmux_mock.capture_pane.return_value = "opencode v1.0\n$ "
    return tmux_mock


@pytest.fixture
def recovery(
    tmux_mock: MagicMock,
    state_machine: BridgeStateMachine,
    config: BridgeConfig,
) -> RecoveryManager:
    return RecoveryManager(
        tmux=tmux_mock,
        state_machine=state_machine,
        config=config,
    )


@pytest.fixture(autouse=True)
def _mock_sleep() -> None:
    """Replace bridge.recovery.asyncio.sleep with a coroutine that yields once."""
    import bridge.recovery

    _real_sleep = asyncio.sleep

    async def _instant_sleep(_duration: float) -> None:
        await _real_sleep(0)

    orig = bridge.recovery.asyncio.sleep
    bridge.recovery.asyncio.sleep = _instant_sleep
    yield
    bridge.recovery.asyncio.sleep = orig


class TestCheckHealth:
    @pytest.mark.asyncio
    async def test_check_health_healthy(self, recovery: RecoveryManager, healthy_mocks: MagicMock) -> None:
        result = await recovery.check_health()
        assert result["healthy"] is True
        assert result["issues"] == []

    @pytest.mark.asyncio
    async def test_check_health_unhealthy_server_dead(self, recovery: RecoveryManager, tmux_mock: MagicMock) -> None:
        tmux_mock.is_server_alive.return_value = False
        tmux_mock.session_exists.return_value = False

        result = await recovery.check_health()
        assert result["healthy"] is False
        assert any("server" in i.lower() for i in result["issues"])
        assert any("session" in i.lower() or "not found" in i.lower() for i in result["issues"])

    @pytest.mark.asyncio
    async def test_check_health_unhealthy_pane_empty(self, recovery: RecoveryManager, tmux_mock: MagicMock) -> None:
        tmux_mock.is_server_alive.return_value = True
        tmux_mock.session_exists.return_value = True
        tmux_mock.capture_pane.return_value = ""

        result = await recovery.check_health()
        assert result["healthy"] is False
        assert any("empty" in i.lower() or "hung" in i.lower() for i in result["issues"])

    @pytest.mark.asyncio
    async def test_check_health_pane_capture_fails(self, recovery: RecoveryManager, tmux_mock: MagicMock) -> None:
        tmux_mock.is_server_alive.return_value = True
        tmux_mock.session_exists.return_value = True
        tmux_mock.capture_pane.side_effect = RuntimeError("tmux error")

        result = await recovery.check_health()
        assert result["healthy"] is False
        assert any("unresponsive" in i.lower() for i in result["issues"])


class TestAttemptRecovery:
    @pytest.mark.asyncio
    async def test_recovery_skips_when_healthy(self, recovery: RecoveryManager, healthy_mocks: MagicMock) -> None:
        result = await recovery.attempt_recovery()
        assert result is True
        healthy_mocks.create_session.assert_not_called()

    @pytest.mark.asyncio
    async def test_recovery_transitions_error_recovering_idle(
        self, recovery: RecoveryManager, tmux_mock: MagicMock, state_machine: BridgeStateMachine
    ) -> None:
        transitions: list[BridgeState] = []

        async def track(_old: BridgeState, new: BridgeState) -> None:
            transitions.append(new)

        state_machine.on_state_change(track)

        # initial chk: server dead → unhealthy; post-recovery chk: all alive → healthy
        tmux_mock.is_server_alive.side_effect = [False, True]
        tmux_mock.session_exists.side_effect = [False, True]
        tmux_mock.capture_pane.return_value = "opencode ready"

        await recovery.attempt_recovery()

        assert transitions == [BridgeState.ERROR, BridgeState.RECOVERING, BridgeState.IDLE]
        tmux_mock.create_session.assert_called_once()

    @pytest.mark.asyncio
    async def test_recovery_first_attempt_succeeds(
        self, recovery: RecoveryManager, tmux_mock: MagicMock, state_machine: BridgeStateMachine
    ) -> None:
        tmux_mock.is_server_alive.side_effect = [False, True]
        tmux_mock.session_exists.side_effect = [False, True]
        tmux_mock.capture_pane.return_value = "opencode ready"

        result = await recovery.attempt_recovery()
        assert result is True
        assert state_machine.current_state == BridgeState.IDLE
        tmux_mock.create_session.assert_called_once()

    @pytest.mark.asyncio
    async def test_recovery_retries_on_failure_then_succeeds(
        self, recovery: RecoveryManager, tmux_mock: MagicMock
    ) -> None:
        # check_health call sequence:
        # 0: initial — is_server_alive=False → session_exists skipped, capture_pane NOT called
        # 1: after attempt 1 — is_server_alive=True, session_exists=True, capture_pane="" → unhealthy
        # 2: after attempt 2 — same → unhealthy
        # 3: after attempt 3 — capture_pane="ready" → healthy
        tmux_mock.is_server_alive.side_effect = [False, True, True, True]
        tmux_mock.session_exists.side_effect = [False, True, True, True]
        tmux_mock.capture_pane.side_effect = ["", "", "opencode ready"]

        result = await recovery.attempt_recovery()
        assert result is True
        assert tmux_mock.create_session.call_count == 3

    @pytest.mark.asyncio
    async def test_recovery_max_retries_raises(
        self, recovery: RecoveryManager, tmux_mock: MagicMock, state_machine: BridgeStateMachine
    ) -> None:
        # All check_health calls → server dead, session gone
        tmux_mock.is_server_alive.return_value = False
        tmux_mock.session_exists.return_value = False

        with pytest.raises(RecoveryError) as exc_info:
            await recovery.attempt_recovery()

        assert "Recovery failed" in str(exc_info.value)
        assert state_machine.current_state == BridgeState.ERROR
        assert tmux_mock.create_session.call_count == 3


class TestMonitorLoop:
    @pytest.mark.asyncio
    async def test_monitor_loop_detects_issue_and_triggers_recovery(
        self, recovery: RecoveryManager, tmux_mock: MagicMock
    ) -> None:
        # chk seq:
        # 0: monitor loop — unhealthy
        # 1: attempt_recovery initial chk — also unhealthy (else short-circuits)
        # 2: post-recovery chk — healthy
        tmux_mock.is_server_alive.side_effect = [False, False, True, True]
        tmux_mock.session_exists.side_effect = [False, False, True, True]
        tmux_mock.capture_pane.return_value = "opencode ready"

        task = asyncio.create_task(recovery.monitor_loop())
        await asyncio.sleep(0.05)
        recovery.stop()
        await task

        assert tmux_mock.create_session.call_count >= 1

    @pytest.mark.asyncio
    async def test_monitor_loop_handles_recovery_exhausted(
        self, recovery: RecoveryManager, tmux_mock: MagicMock, state_machine: BridgeStateMachine
    ) -> None:
        # monitor loop chk → unhealthy; attempt_recovery initial chk → also unhealthy
        # then max_retries=1 fails and raises RecoveryError (caught by monitor)
        tmux_mock.is_server_alive.return_value = False
        tmux_mock.session_exists.return_value = False
        recovery.max_retries = 1

        task = asyncio.create_task(recovery.monitor_loop())
        await asyncio.sleep(0.05)
        recovery.stop()
        await task

        assert tmux_mock.create_session.call_count >= 1
