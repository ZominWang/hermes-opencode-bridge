"""Tests for bridge/state_machine.py — BridgeStateMachine, InvalidStateTransition."""

import pytest

from bridge.state_machine import BridgeStateMachine, InvalidStateTransition
from bridge.types import BridgeState


class TestInitialState:
    def test_initial_state(self):
        sm = BridgeStateMachine()
        assert sm.current_state == BridgeState.IDLE

    def test_initial_state_explicit(self):
        sm = BridgeStateMachine(initial_state=BridgeState.BUSY)
        assert sm.current_state == BridgeState.BUSY


class TestValidTransition:
    @pytest.mark.asyncio
    async def test_valid_transition_idle_to_busy(self):
        sm = BridgeStateMachine()
        result = await sm.transition(BridgeState.BUSY)
        assert result is True
        assert sm.current_state == BridgeState.BUSY

    @pytest.mark.asyncio
    async def test_valid_transition_chain_idle_busy_idle(self):
        sm = BridgeStateMachine()
        await sm.transition(BridgeState.BUSY)
        assert sm.current_state == BridgeState.BUSY
        result = await sm.transition(BridgeState.IDLE)
        assert result is True
        assert sm.current_state == BridgeState.IDLE


class TestInvalidTransition:
    @pytest.mark.asyncio
    async def test_invalid_transition_idle_to_recovering(self):
        sm = BridgeStateMachine()
        with pytest.raises(InvalidStateTransition) as exc_info:
            await sm.transition(BridgeState.RECOVERING)
        assert exc_info.value.from_state == BridgeState.IDLE
        assert exc_info.value.to_state == BridgeState.RECOVERING
        assert "IDLE" in str(exc_info.value)
        assert "RECOVERING" in str(exc_info.value)

    @pytest.mark.asyncio
    async def test_invalid_transition_error_to_busy(self):
        sm = BridgeStateMachine(initial_state=BridgeState.ERROR)
        with pytest.raises(InvalidStateTransition):
            await sm.transition(BridgeState.BUSY)

    @pytest.mark.asyncio
    async def test_invalid_transition_state_unchanged_on_failure(self):
        sm = BridgeStateMachine()
        try:
            await sm.transition(BridgeState.RECOVERING)
        except InvalidStateTransition:
            pass
        assert sm.current_state == BridgeState.IDLE


class TestAllValidTransitions:
    @pytest.mark.asyncio
    async def test_all_valid_transitions(self):
        valid_pairs = [
            (BridgeState.IDLE, BridgeState.BUSY),
            (BridgeState.IDLE, BridgeState.ERROR),
            (BridgeState.BUSY, BridgeState.IDLE),
            (BridgeState.BUSY, BridgeState.WAITING_CLARIFICATION),
            (BridgeState.BUSY, BridgeState.ERROR),
            (BridgeState.WAITING_CLARIFICATION, BridgeState.BUSY),
            (BridgeState.WAITING_CLARIFICATION, BridgeState.IDLE),
            (BridgeState.ERROR, BridgeState.RECOVERING),
            (BridgeState.RECOVERING, BridgeState.IDLE),
            (BridgeState.RECOVERING, BridgeState.ERROR),
        ]
        for from_state, to_state in valid_pairs:
            sm = BridgeStateMachine(initial_state=from_state)
            result = await sm.transition(to_state)
            assert result is True, f"Failed: {from_state.value} -> {to_state.value}"
            assert sm.current_state == to_state, (
                f"State mismatch: expected {to_state.value}, got {sm.current_state.value}"
            )


class TestErrorTransitions:
    @pytest.mark.asyncio
    async def test_error_transition_chain(self):
        sm = BridgeStateMachine()
        await sm.transition(BridgeState.BUSY)
        await sm.transition(BridgeState.ERROR)
        assert sm.current_state == BridgeState.ERROR
        await sm.transition(BridgeState.RECOVERING)
        assert sm.current_state == BridgeState.RECOVERING
        await sm.transition(BridgeState.IDLE)
        assert sm.current_state == BridgeState.IDLE

    @pytest.mark.asyncio
    async def test_error_to_recovering_failure_back_to_error(self):
        sm = BridgeStateMachine(initial_state=BridgeState.ERROR)
        await sm.transition(BridgeState.RECOVERING)
        assert sm.current_state == BridgeState.RECOVERING
        await sm.transition(BridgeState.ERROR)
        assert sm.current_state == BridgeState.ERROR

    @pytest.mark.asyncio
    async def test_idle_to_error(self):
        sm = BridgeStateMachine()
        await sm.transition(BridgeState.ERROR)
        assert sm.current_state == BridgeState.ERROR


class TestClarificationFlow:
    @pytest.mark.asyncio
    async def test_clarification_flow_full_cycle(self):
        sm = BridgeStateMachine()
        await sm.transition(BridgeState.BUSY)
        await sm.transition(BridgeState.WAITING_CLARIFICATION)
        assert sm.current_state == BridgeState.WAITING_CLARIFICATION
        await sm.transition(BridgeState.BUSY)
        assert sm.current_state == BridgeState.BUSY
        await sm.transition(BridgeState.IDLE)
        assert sm.current_state == BridgeState.IDLE

    @pytest.mark.asyncio
    async def test_clarification_timeout_to_idle(self):
        sm = BridgeStateMachine()
        await sm.transition(BridgeState.BUSY)
        await sm.transition(BridgeState.WAITING_CLARIFICATION)
        await sm.transition(BridgeState.IDLE)
        assert sm.current_state == BridgeState.IDLE


class TestStateChangeCallback:
    @pytest.mark.asyncio
    async def test_single_callback_called_with_correct_states(self):
        sm = BridgeStateMachine()
        captured = []

        async def my_callback(old_state, new_state):
            captured.append((old_state, new_state))

        sm.on_state_change(my_callback)
        await sm.transition(BridgeState.BUSY)

        assert len(captured) == 1
        assert captured[0] == (BridgeState.IDLE, BridgeState.BUSY)

    @pytest.mark.asyncio
    async def test_multiple_callbacks_both_fire(self):
        sm = BridgeStateMachine()
        results = []

        async def cb1(old, new):
            results.append(("cb1", old, new))

        async def cb2(old, new):
            results.append(("cb2", old, new))

        sm.on_state_change(cb1)
        sm.on_state_change(cb2)
        await sm.transition(BridgeState.BUSY)

        assert len(results) == 2
        assert ("cb1", BridgeState.IDLE, BridgeState.BUSY) in results
        assert ("cb2", BridgeState.IDLE, BridgeState.BUSY) in results

    @pytest.mark.asyncio
    async def test_callback_not_called_on_failed_transition(self):
        sm = BridgeStateMachine()
        captured = []

        async def my_callback(old_state, new_state):
            captured.append((old_state, new_state))

        sm.on_state_change(my_callback)
        with pytest.raises(InvalidStateTransition):
            await sm.transition(BridgeState.RECOVERING)

        assert len(captured) == 0

    @pytest.mark.asyncio
    async def test_callback_fires_on_every_transition_in_chain(self):
        sm = BridgeStateMachine()
        events = []

        async def tracker(old, new):
            events.append((old, new))

        sm.on_state_change(tracker)
        await sm.transition(BridgeState.BUSY)
        await sm.transition(BridgeState.IDLE)

        assert len(events) == 2
        assert events[0] == (BridgeState.IDLE, BridgeState.BUSY)
        assert events[1] == (BridgeState.BUSY, BridgeState.IDLE)

    @pytest.mark.asyncio
    async def test_no_callbacks_no_error(self):
        sm = BridgeStateMachine()
        result = await sm.transition(BridgeState.BUSY)
        assert result is True
        assert sm.current_state == BridgeState.BUSY
