"""Auto-recovery system for the Hermes-OpenCode bridge.

Detects tmux failures (server dead, session gone, pane unresponsive) and attempts
to recreate the session with cleanup of stale sockets.  Known tmux failure modes
are documented in ``~/.hermes/docs/opencode-tmux-relay/04-故障排除.md``.

Implements bounded retry (max 3 attempts) with full state-machine integration
(ERROR → RECOVERING → IDLE).  Every recovery step is logged via structlog.
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from bridge.logging import get_logger
from bridge.tmux import TmuxManager, _clean_stale_sockets
from bridge.types import BridgeState

if TYPE_CHECKING:
    from bridge.config import BridgeConfig
    from bridge.state_machine import BridgeStateMachine

logger = get_logger(__name__)


class RecoveryError(Exception):
    """Raised when all recovery attempts have been exhausted."""

    def __init__(self, message: str = "Recovery failed after max retries") -> None:
        super().__init__(message)


class RecoveryManager:
    """Detect tmux failures and recover via bounded retry with state-machine integration.

    Known failure modes (from troubleshooting doc):
    - "no server running" / "error connecting" → tmux server dead
    - session not found → session was killed or crashed
    - pane empty / unresponsive → opencode hung

    Recovery steps:
    1. Clean stale ``/tmp/tmux-*`` socket directories
    2. Recreate session via ``TmuxManager.create_session``
    3. Wait 5 s for session to stabilise
    4. Re-check health — if healthy, return to IDLE

    Parameters
    ----------
    tmux:
        Instance of :class:`~bridge.tmux.TmuxManager` for session operations.
    state_machine:
        Instance of :class:`~bridge.state_machine.BridgeStateMachine` for validated
        ERROR → RECOVERING → IDLE transitions.
    config:
        Bridge configuration (workdir, opencode_cmd, etc.).
    max_retries:
        Maximum recovery attempts before raising :exc:`RecoveryError`.  Default 3.
    """

    def __init__(
        self,
        tmux: TmuxManager,
        state_machine: BridgeStateMachine,
        config: BridgeConfig,
        max_retries: int = 3,
    ) -> None:
        self.tmux = tmux
        self.state_machine = state_machine
        self.config = config
        self.max_retries = max_retries
        self._stop_monitor = asyncio.Event()

    # ------------------------------------------------------------------ health

    async def check_health(self) -> dict:
        """Run a health check on the tmux session and return a result dict.

        Checks performed:
        - tmux server alive (``list-sessions``)
        - session exists (``has-session``)
        - pane responsive (``capture-pane`` returns content)

        Returns
        -------
        dict
            ``{"healthy": bool, "issues": list[str]}``
        """
        issues: list[str] = []

        server_alive = await self.tmux.is_server_alive()
        if not server_alive:
            issues.append("tmux server not running")

        session_exists = await self.tmux.session_exists()
        if not session_exists:
            issues.append(f"session '{self.tmux.session_name}' not found")

        # Only check pane responsiveness if both server and session are ok
        pane_ok = True
        if server_alive and session_exists:
            try:
                content = await self.tmux.capture_pane()
                if not content.strip():
                    issues.append("pane is empty (opencode may be hung)")
                    pane_ok = False
            except Exception:
                issues.append("pane unresponsive (capture-pane failed)")
                pane_ok = False

        healthy = len(issues) == 0
        logger.debug(
            "health_check",
            healthy=healthy,
            server_alive=server_alive,
            session_exists=session_exists,
            pane_ok=pane_ok,
            issues=issues,
        )
        return {"healthy": healthy, "issues": issues}

    # --------------------------------------------------------------- recovery

    async def attempt_recovery(self) -> bool:
        """Attempt to restore the tmux session.

        If the system is already healthy the method returns ``True`` immediately
        without any state transition.

        Otherwise the recovery loop runs for at most *max_retries* attempts:

        1. Transition the state machine to ``RECOVERING``.
        2. Clean stale sockets in ``/tmp/tmux-*``.
        3. Re-create the session via :meth:`TmuxManager.create_session`.
        4. Wait 5 seconds for the session to stabilise.
        5. Re-check health.  If healthy → transition to ``IDLE``, return ``True``.

        If all retries are exhausted the state machine transitions to ``ERROR``
        and :exc:`RecoveryError` is raised.

        Returns
        -------
        bool
            ``True`` on successful recovery.

        Raises
        ------
        RecoveryError
            When *max_retries* attempts all fail.
        """
        health = await self.check_health()
        if health["healthy"]:
            logger.info("recovery_skipped", reason="already healthy")
            return True

        logger.warning(
            "recovery_starting",
            issues=health["issues"],
            max_retries=self.max_retries,
        )

        # Transition to RECOVERING (only valid from ERROR)
        current = self.state_machine.current_state
        if current != BridgeState.ERROR:
            # Transition to ERROR first, then RECOVERING
            await self.state_machine.transition(BridgeState.ERROR)
        await self.state_machine.transition(BridgeState.RECOVERING)

        for attempt in range(1, self.max_retries + 1):
            logger.info("recovery_attempt", attempt=attempt, max=self.max_retries)

            try:
                _clean_stale_sockets()
                await self.tmux.create_session(
                    workdir=self.config.workdir,
                    opencode_cmd=self.config.opencode_cmd,
                )
            except Exception as exc:
                logger.error(
                    "recovery_attempt_failed",
                    attempt=attempt,
                    error=str(exc),
                )
                if attempt == self.max_retries:
                    break
                await asyncio.sleep(5)
                continue

            await asyncio.sleep(5)
            health = await self.check_health()
            if health["healthy"]:
                logger.info("recovery_success", attempt=attempt)
                await self.state_machine.transition(BridgeState.IDLE)
                return True

            logger.warning(
                "recovery_attempt_unhealthy",
                attempt=attempt,
                issues=health["issues"],
            )

        # All retries exhausted
        await self.state_machine.transition(BridgeState.ERROR)
        raise RecoveryError(
            f"Recovery failed after {self.max_retries} attempts: "
            f"{health['issues']}"
        )

    # --------------------------------------------------------------- monitor

    async def monitor_loop(self) -> None:
        """Run a background health-monitoring loop.

        Every 10 seconds :meth:`check_health` is called.  When the session is
        flagged as unhealthy, :meth:`attempt_recovery` is invoked automatically.

        The loop continues until :meth:`stop` is called, which sets an internal
        :class:`asyncio.Event`.
        """
        logger.info("monitor_loop_started", interval=10)
        while not self._stop_monitor.is_set():
            try:
                health = await self.check_health()
                if not health["healthy"]:
                    logger.warning("monitor_detected_issue", issues=health["issues"])
                    try:
                        await self.attempt_recovery()
                    except RecoveryError as exc:
                        logger.error(
                            "monitor_recovery_exhausted",
                            error=str(exc),
                        )
            except Exception as exc:
                logger.error("monitor_error", error=str(exc))

            # Sleep in 1 s chunks so we can respond to stop() quickly
            for _ in range(10):
                if self._stop_monitor.is_set():
                    break
                await asyncio.sleep(1)

        logger.info("monitor_loop_stopped")

    def stop(self) -> None:
        """Signal the monitor loop to stop."""
        self._stop_monitor.set()
