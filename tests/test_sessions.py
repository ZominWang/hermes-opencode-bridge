"""Tests for bridge.sessions — Session management and clarification loops."""

from __future__ import annotations

import time
from unittest.mock import AsyncMock, MagicMock

import pytest

from bridge.config import BridgeConfig
from bridge.sessions import Session, SessionManager
from bridge.types import BridgeState, Message


# ------------------------------------------------------------------ #
#  Helpers                                                            #
# ------------------------------------------------------------------ #

def _make_message(
    id: str = "msg-1",
    chat_id: str = "chat-1",
    content: str = "hello world",
) -> Message:
    return Message(
        id=id,
        sender_id="user-1",
        chat_id=chat_id,
        platform="test-platform",
        content=content,
    )


def _make_config(**kwargs) -> BridgeConfig:
    defaults = {
        "session_timeout": 600,
        "max_clarification_rounds": 5,
    }
    defaults.update(kwargs)
    return BridgeConfig(**defaults)


def _make_manager(config=None, state_machine=None, extractor=None, hermes_client=None, reply_handler=None):
    config = config or _make_config()
    state_machine = state_machine or _make_state_machine(BridgeState.BUSY)
    extractor = extractor or MagicMock()
    hermes_client = hermes_client or MagicMock(send_message=AsyncMock(return_value=True))
    return SessionManager(
        config=config,
        state_machine=state_machine,
        extractor=extractor,
        hermes_client=hermes_client,
        reply_handler=reply_handler,
    )


def _make_state_machine(state: BridgeState = BridgeState.BUSY):
    sm = MagicMock()
    sm.current_state = state
    sm.transition = AsyncMock(return_value=True)
    return sm


# ------------------------------------------------------------------ #
#  Tests                                                              #
# ------------------------------------------------------------------ #

class TestCreateSession:
    @pytest.mark.asyncio
    async def test_start_session_creates_with_correct_fields(self):
        """start_session populates session_id, chat_id, messages, state, timestamps."""
        sm = _make_state_machine(BridgeState.BUSY)
        mgr = _make_manager(state_machine=sm)
        msg = _make_message(chat_id="chat-abc")

        session = await mgr.start_session(msg)

        assert session.chat_id == "chat-abc"
        assert isinstance(session.session_id, str)
        assert len(session.session_id) > 0
        assert session.state == BridgeState.BUSY
        assert len(session.messages) == 1
        assert session.messages[0] is msg
        assert session.created_at > 0
        assert session.last_activity > 0
        assert session.clarification_rounds == 0
        assert session.session_id in mgr.active_sessions


class TestClarificationDetected:
    @pytest.mark.asyncio
    async def test_clarification_detected_forwards_question(self):
        """When is_clarification_needed returns True, question is forwarded to user."""
        extractor = MagicMock()
        extractor.is_clarification_needed = MagicMock(return_value=True)
        hermes_client = MagicMock()
        hermes_client.send_message = AsyncMock(return_value=True)
        sm = _make_state_machine(BridgeState.BUSY)
        mgr = _make_manager(
            state_machine=sm,
            extractor=extractor,
            hermes_client=hermes_client,
        )
        msg = _make_message(chat_id="chat-1")
        session = await mgr.start_session(msg)

        pane_text = "┃  Which file should I modify?\n\nctrl+p commands"
        result = await mgr.handle_clarification(pane_text, session)

        assert result is not None
        assert "?" in result
        extractor.is_clarification_needed.assert_called_once_with(pane_text)
        hermes_client.send_message.assert_called_once()
        call_kwargs = hermes_client.send_message.call_args.kwargs
        assert call_kwargs["chat_id"] == "chat-1"
        assert call_kwargs["platform"] == "test-platform"
        sm.transition.assert_called_with(BridgeState.WAITING_CLARIFICATION)
        assert session.state == BridgeState.WAITING_CLARIFICATION


class TestClarificationNotNeeded:
    @pytest.mark.asyncio
    async def test_clarification_not_needed_returns_none(self):
        """When is_clarification_needed returns False, None is returned."""
        extractor = MagicMock()
        extractor.is_clarification_needed = MagicMock(return_value=False)
        hermes_client = MagicMock()
        hermes_client.send_message = AsyncMock()
        sm = _make_state_machine(BridgeState.BUSY)
        mgr = _make_manager(
            state_machine=sm,
            extractor=extractor,
            hermes_client=hermes_client,
        )
        msg = _make_message()
        session = await mgr.start_session(msg)

        result = await mgr.handle_clarification("some normal text", session)

        assert result is None
        extractor.is_clarification_needed.assert_called_once_with("some normal text")
        hermes_client.send_message.assert_not_called()
        # state should not have changed
        assert session.state == BridgeState.BUSY


class TestUserReplyAdvancesSession:
    @pytest.mark.asyncio
    async def test_user_reply_increments_rounds_and_returns_to_busy(self):
        """WAITING_CLARIFICATION → user reply → rounds++ → back to BUSY."""
        sm = _make_state_machine(BridgeState.WAITING_CLARIFICATION)
        reply_handler = AsyncMock()
        hermes_client = MagicMock()
        hermes_client.send_message = AsyncMock()
        mgr = _make_manager(
            state_machine=sm,
            hermes_client=hermes_client,
            reply_handler=reply_handler,
        )
        # Insert a session directly in WAITING_CLARIFICATION
        session = Session(
            session_id="sess-1",
            chat_id="chat-1",
            messages=[_make_message()],
            state=BridgeState.WAITING_CLARIFICATION,
        )
        mgr.active_sessions["sess-1"] = session

        reply_msg = _make_message(id="reply-1", chat_id="chat-1", content="modify foo.py")
        await mgr.handle_user_reply(reply_msg)

        assert session.clarification_rounds == 1
        # reply_handler forwards to OpenCode
        reply_handler.assert_called_once_with("modify foo.py")
        # transitions back to BUSY
        sm.transition.assert_called_with(BridgeState.BUSY)
        assert session.state == BridgeState.BUSY
        # reply message appended
        assert session.messages[-1] is reply_msg


class TestMaxRoundsEscalates:
    @pytest.mark.asyncio
    async def test_max_rounds_escalates_session_ends(self):
        """After max_clarification_rounds replies, session ends and state returns to IDLE."""
        config = _make_config(max_clarification_rounds=3)
        sm = _make_state_machine(BridgeState.WAITING_CLARIFICATION)
        reply_handler = AsyncMock()
        hermes_client = MagicMock()
        hermes_client.send_message = AsyncMock()
        mgr = _make_manager(
            config=config,
            state_machine=sm,
            hermes_client=hermes_client,
            reply_handler=reply_handler,
        )
        # Session already at the limit
        session = Session(
            session_id="sess-1",
            chat_id="chat-1",
            messages=[_make_message()],
            state=BridgeState.WAITING_CLARIFICATION,
            clarification_rounds=3,
        )
        mgr.active_sessions["sess-1"] = session

        reply_msg = _make_message(id="reply-4", chat_id="chat-1", content="one more reply")
        await mgr.handle_user_reply(reply_msg)

        assert session.clarification_rounds == 4  # incremented beyond max
        assert "sess-1" not in mgr.active_sessions  # session removed
        sm.transition.assert_called_with(BridgeState.IDLE)
        reply_handler.assert_called_once_with("one more reply")
        # Notified user about escalation
        assert hermes_client.send_message.call_count >= 1


class TestSessionTimeout:
    @pytest.mark.asyncio
    async def test_expired_session_cleaned_up_state_returns_to_idle(self):
        """Expired sessions are removed and state machine returns to IDLE."""
        sm = _make_state_machine(BridgeState.WAITING_CLARIFICATION)
        hermes_client = MagicMock()
        hermes_client.send_message = AsyncMock()
        mgr = _make_manager(state_machine=sm, hermes_client=hermes_client)
        # Session with very old last_activity
        session = Session(
            session_id="sess-old",
            chat_id="chat-1",
            messages=[_make_message()],
            state=BridgeState.WAITING_CLARIFICATION,
            last_activity=time.time() - 1000,
        )
        mgr.active_sessions["sess-old"] = session

        expired = await mgr.cleanup_expired_sessions()

        assert len(expired) == 1
        assert expired[0] is session
        assert "sess-old" not in mgr.active_sessions
        sm.transition.assert_called_with(BridgeState.IDLE)
        hermes_client.send_message.assert_called_once()


class TestEndSession:
    @pytest.mark.asyncio
    async def test_end_session_removes_session_and_returns_to_idle(self):
        """end_session removes the session and transitions state machine to IDLE."""
        sm = _make_state_machine(BridgeState.BUSY)
        mgr = _make_manager(state_machine=sm)
        session = Session(
            session_id="sess-1",
            chat_id="chat-1",
            messages=[_make_message()],
            state=BridgeState.BUSY,
        )
        mgr.active_sessions["sess-1"] = session

        await mgr.end_session("sess-1")

        assert "sess-1" not in mgr.active_sessions
        sm.transition.assert_called_with(BridgeState.IDLE)
