"""Bridge state machine — tracks processing state with validated transitions.

Pure in-memory state logic. No tmux or extractor dependencies.
Uses BridgeState enum from bridge.types and get_logger from bridge.logging.
"""

from __future__ import annotations

from typing import Callable, Awaitable

from bridge.logging import get_logger
from bridge.types import BridgeState

logger = get_logger(__name__)

_VALID_TRANSITIONS: dict[BridgeState, set[BridgeState]] = {
    BridgeState.IDLE: {BridgeState.BUSY, BridgeState.ERROR},
    BridgeState.BUSY: {
        BridgeState.IDLE,
        BridgeState.WAITING_CLARIFICATION,
        BridgeState.ERROR,
    },
    BridgeState.WAITING_CLARIFICATION: {BridgeState.BUSY, BridgeState.IDLE},
    BridgeState.ERROR: {BridgeState.RECOVERING},
    BridgeState.RECOVERING: {BridgeState.IDLE, BridgeState.ERROR},
}


class InvalidStateTransition(Exception):
    """Raised when an invalid state transition is attempted."""

    def __init__(self, from_state: BridgeState, to_state: BridgeState) -> None:
        self.from_state = from_state
        self.to_state = to_state
        super().__init__(
            f"Invalid transition: {from_state.value} -> {to_state.value}"
        )


class BridgeStateMachine:
    """Tracks bridge processing state with validated transitions and callbacks.

    Usage::

        sm = BridgeStateMachine(initial_state=BridgeState.IDLE)
        sm.on_state_change(my_async_callback)
        sm.transition(BridgeState.BUSY)  # fires callbacks, logs state change
    """

    def __init__(self, initial_state: BridgeState = BridgeState.IDLE) -> None:
        self._state: BridgeState = initial_state
        self._callbacks: list[Callable[[BridgeState, BridgeState], Awaitable[None]]] = []

    @property
    def current_state(self) -> BridgeState:
        """Return the current bridge state."""
        return self._state

    async def transition(self, to_state: BridgeState) -> bool:
        """Transition to *to_state* if valid, otherwise raise InvalidStateTransition.

        On success, fires all registered callbacks via :meth:`_emit_state_change`
        and returns True. Never returns False.
        """
        valid_targets = _VALID_TRANSITIONS.get(self._state, set())
        if to_state not in valid_targets:
            raise InvalidStateTransition(self._state, to_state)

        old_state = self._state
        self._state = to_state
        logger.info(
            "state_transition",
            old_state=old_state.value,
            new_state=to_state.value,
        )
        await self._emit_state_change(old_state, to_state)
        return True

    def on_state_change(
        self, callback: Callable[[BridgeState, BridgeState], Awaitable[None]]
    ) -> None:
        """Register an async *callback* that fires on every state transition.

        The callback receives ``(old_state, new_state)`` and will be called
        by :meth:`_emit_state_change` at transition time.
        """
        self._callbacks.append(callback)

    async def _emit_state_change(
        self, old_state: BridgeState, new_state: BridgeState
    ) -> None:
        """Fire all registered callbacks with the state change event."""
        for callback in self._callbacks:
            await callback(old_state, new_state)
