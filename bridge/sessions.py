"""Session management for OpenCode clarification loops.

Tracks conversational sessions where OpenCode asks clarifying questions and
users reply. Enforces session timeouts and maximum clarification rounds.
"""

from __future__ import annotations

import time
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable, Awaitable

from bridge.logging import get_logger
from bridge.types import BridgeState, Message

if TYPE_CHECKING:
    from bridge.config import BridgeConfig
    from bridge.extractor import AnswerExtractor
    from bridge.state_machine import BridgeStateMachine

logger = get_logger(__name__)


@dataclass
class Session:
    """A conversational session wrapping one or more clarification rounds.

    Each session starts when a user message triggers processing and may involve
    multiple back-and-forth rounds if OpenCode asks clarifying questions.
    """

    session_id: str
    chat_id: str
    messages: list[Message] = field(default_factory=list)
    state: BridgeState = BridgeState.IDLE
    created_at: float = field(default_factory=time.time)
    last_activity: float = field(default_factory=time.time)
    clarification_rounds: int = 0


class SessionTimeoutError(Exception):
    """Raised when a session exceeds the configured session timeout."""

    def __init__(self, session_id: str, timeout: int) -> None:
        self.session_id = session_id
        self.timeout = timeout
        super().__init__(
            f"Session {session_id} timed out after {timeout}s of inactivity"
        )


class SessionManager:
    """Manages active conversational sessions with timeout and round limits.

    Parameters
    ----------
    config:
        BridgeConfig with session_timeout and max_clarification_rounds.
    state_machine:
        BridgeStateMachine tracking IDLE/BUSY/WAITING_CLARIFICATION transitions.
    extractor:
        AnswerExtractor class for detecting clarifications in pane text.
    hermes_client:
        HermesClient for forwarding questions to users via the chat platform.
    reply_handler:
        Optional async callable that sends user reply text back to OpenCode.
        Signature: ``async def reply_handler(text: str) -> None``.
        When omitted, replies are NOT forwarded (useful for testing).
    """

    def __init__(
        self,
        config: BridgeConfig,
        state_machine: BridgeStateMachine,
        extractor: type[AnswerExtractor],
        hermes_client,
        reply_handler: Callable[[str], Awaitable[None]] | None = None,
    ) -> None:
        self.config = config
        self.state_machine = state_machine
        self.extractor = extractor
        self.hermes_client = hermes_client
        self.reply_handler = reply_handler
        self.active_sessions: dict[str, Session] = {}

    # ------------------------------------------------------------------ #
    #  Public API                                                         #
    # ------------------------------------------------------------------ #

    async def start_session(self, msg: Message) -> Session:
        """Create a new session from the first user *msg* and store it.

        The session is keyed by a newly generated UUID and linked to the
        message's ``chat_id``.  The state machine is assumed to already be
        BUSY when this is called.
        """
        session = Session(
            session_id=str(uuid.uuid4()),
            chat_id=msg.chat_id,
            messages=[msg],
            state=self.state_machine.current_state,
        )
        self.active_sessions[session.session_id] = session
        logger.info(
            "session.created",
            session_id=session.session_id,
            chat_id=session.chat_id,
        )
        return session

    async def handle_clarification(
        self, pane_text: str, session: Session
    ) -> str | None:
        """Check *pane_text* for a clarification question and forward it.

        Returns the question text if a clarification is detected, otherwise
        ``None``.  On detection the state machine is transitioned to
        ``WAITING_CLARIFICATION`` and the question is forwarded to the user
        via ``hermes_client``.
        """
        if not self.extractor.is_clarification_needed(pane_text):
            return None

        # Extract the question text from prompt-adjacent lines
        question_lines: list[str] = []
        for line in pane_text.split("\n"):
            stripped = line.strip()
            if "┃" in stripped and "?" in stripped:
                question_lines.append(stripped)
        question = "\n".join(question_lines) if question_lines else pane_text.strip()

        # Forward question to the user
        try:
            await self.hermes_client.send_message(
                platform=session.messages[0].platform if session.messages else "unknown",
                chat_id=session.chat_id,
                content=question,
            )
        except Exception:
            logger.warning(
                "clarification.forward_failed",
                session_id=session.session_id,
                chat_id=session.chat_id,
                exc_info=True,
            )

        # Transition state
        await self.state_machine.transition(BridgeState.WAITING_CLARIFICATION)
        session.state = BridgeState.WAITING_CLARIFICATION
        session.last_activity = time.time()

        logger.info(
            "clarification.detected",
            session_id=session.session_id,
            chat_id=session.chat_id,
            question=question[:200],
        )
        return question

    async def handle_user_reply(self, msg: Message) -> None:
        """Process a user reply to a pending clarification.

        Finds the session by *msg.chat_id*, forwards the reply to OpenCode
        (if configured), increments the clarification round counter, and
        transitions back to BUSY.  If ``max_clarification_rounds`` is
        exceeded, the session is ended and state returns to IDLE.
        """
        session = self._find_session_by_chat_id(msg.chat_id)
        if session is None:
            logger.warning("reply.no_session", chat_id=msg.chat_id)
            return

        if session.state != BridgeState.WAITING_CLARIFICATION:
            logger.warning(
                "reply.wrong_state",
                session_id=session.session_id,
                state=session.state.value,
            )
            return

        # Append message to session history
        session.messages.append(msg)

        # Forward reply to OpenCode (via tmux / handler)
        if self.reply_handler is not None:
            await self.reply_handler(msg.content)

        # Increment round counter
        session.clarification_rounds += 1
        session.last_activity = time.time()

        logger.info(
            "reply.processed",
            session_id=session.session_id,
            round=session.clarification_rounds,
            max_rounds=self.config.max_clarification_rounds,
        )

        # Check round limit
        if session.clarification_rounds > self.config.max_clarification_rounds:
            await self._escalate_session(session)
        else:
            # Resume processing — transition back to BUSY
            await self.state_machine.transition(BridgeState.BUSY)
            session.state = BridgeState.BUSY
            session.last_activity = time.time()

    async def cleanup_expired_sessions(self) -> list[Session]:
        """Remove sessions that have been inactive beyond ``session_timeout``.

        Returns the list of removed (expired) sessions.  Transitions the state
        machine back to IDLE if any sessions were cleaned up.
        """
        now = time.time()
        timeout = self.config.session_timeout
        expired: list[Session] = []

        for session_id, session in list(self.active_sessions.items()):
            if (now - session.last_activity) > timeout:
                expired.append(session)
                del self.active_sessions[session_id]
                logger.warning(
                    "session.expired",
                    session_id=session_id,
                    chat_id=session.chat_id,
                    inactive_seconds=now - session.last_activity,
                )

                # Notify user of expiry
                try:
                    await self.hermes_client.send_message(
                        platform=session.messages[0].platform
                        if session.messages
                        else "unknown",
                        chat_id=session.chat_id,
                        content="This session has expired due to inactivity.",
                    )
                except Exception:
                    logger.warning(
                        "expiry.notify_failed",
                        session_id=session_id,
                        exc_info=True,
                    )

        if expired:
            try:
                await self.state_machine.transition(BridgeState.IDLE)
            except Exception:
                pass

        return expired

    async def end_session(self, session_id: str) -> None:
        """Remove *session_id* from active sessions and return state to IDLE."""
        session = self.active_sessions.pop(session_id, None)
        if session is None:
            logger.warning("end_session.not_found", session_id=session_id)
            return

        logger.info(
            "session.ended",
            session_id=session_id,
            chat_id=session.chat_id,
            rounds=session.clarification_rounds,
        )

        try:
            await self.state_machine.transition(BridgeState.IDLE)
        except Exception:
            pass

    # ------------------------------------------------------------------ #
    #  Private helpers                                                     #
    # ------------------------------------------------------------------ #

    def _find_session_by_chat_id(self, chat_id: str) -> Session | None:
        """Return the first active session matching *chat_id*, or None."""
        for session in self.active_sessions.values():
            if session.chat_id == chat_id:
                return session
        return None

    async def _escalate_session(self, session: Session) -> None:
        """End *session* after exceeding max clarification rounds."""
        logger.warning(
            "session.escalated",
            session_id=session.session_id,
            chat_id=session.chat_id,
            rounds=session.clarification_rounds,
        )
        # Notify the user
        try:
            await self.hermes_client.send_message(
                platform=session.messages[0].platform
                if session.messages
                else "unknown",
                chat_id=session.chat_id,
                content=(
                    f"Maximum clarification rounds "
                    f"({self.config.max_clarification_rounds}) reached. "
                    f"Please re-submit your request with more details."
                ),
            )
        except Exception:
            logger.warning(
                "escalate.notify_failed",
                session_id=session.session_id,
                exc_info=True,
            )

        self.active_sessions.pop(session.session_id, None)
        try:
            await self.state_machine.transition(BridgeState.IDLE)
        except Exception:
            pass
