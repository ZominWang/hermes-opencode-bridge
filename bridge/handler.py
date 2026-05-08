"""RequestHandler — orchestrates the full message pipeline."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from bridge.types import BridgeState, Message, MessageStatus

if TYPE_CHECKING:
    from bridge.config import BridgeConfig
    from bridge.extractor import AnswerExtractor
    from bridge.queue import MessageQueue
    from bridge.state_machine import BridgeStateMachine
    from bridge.tmux import TmuxManager
    from structlog.stdlib import BoundLogger


class MessageTimeoutError(Exception):
    """Raised when polling for an answer exceeds the configured timeout."""


class RequestHandler:
    """Orchestrates the full message pipeline: queue → tmux → extractor.

    Parameters
    ----------
    queue:
        MessageQueue for tracking pending messages.
    tmux:
        TmuxManager for sending keystrokes and capturing pane output.
    state_machine:
        BridgeStateMachine tracking IDLE/BUSY/ERROR transitions.
    extractor:
        AnswerExtractor for parsing pane content and extracting answers.
    config:
        BridgeConfig with timeout / poll_interval settings.
    logger:
        Structlog BoundLogger for structured logging.
    """

    def __init__(
        self,
        queue: MessageQueue,
        tmux: TmuxManager,
        state_machine: BridgeStateMachine,
        extractor: type[AnswerExtractor],
        config: BridgeConfig,
        logger: BoundLogger,
    ) -> None:
        self.queue = queue
        self.tmux = tmux
        self.state_machine = state_machine
        self.extractor = extractor
        self.config = config
        self.logger = logger

    # ------------------------------------------------------------------ #
    #  Public API                                                         #
    # ------------------------------------------------------------------ #

    async def handle_message(self, msg: Message) -> Message:
        """Process a single message through the full pipeline.

        1. Mark status SENDING
        2. Wait until bridge is IDLE
        3. Transition to BUSY
        4. Send message via tmux
        5. Poll pane for Done marker
        6. Extract answer
        7. Mark DONE and return

        Raises MessageTimeoutError if no answer is received within the
        configured ``message_timeout``.
        """
        self.logger.info("handler.received", message_id=msg.id, content=msg.content)

        # 1. Update status to SENDING
        msg.status = MessageStatus.SENDING

        # 2. Wait until bridge is IDLE
        await self._wait_for_idle()

        # 3. Transition to BUSY
        await self.state_machine.transition(BridgeState.BUSY)
        self.logger.debug("handler.state", state=self.state_machine.current_state.value)

        try:
            # 4. Send message via tmux
            await self.tmux.send_keys(msg.content)
            self.logger.debug("handler.sent", message_id=msg.id)

            # 5-8. Poll for Done, extract answer
            answer = await self._poll_for_done(
                sent_message=msg.content,
                timeout=self.config.message_timeout,
            )

            # 7. Update status to DONE, attach answer
            msg.status = MessageStatus.DONE
            msg.answer = answer
            self.logger.info("handler.done", message_id=msg.id)

        except MessageTimeoutError:
            msg.status = MessageStatus.FAILED
            self.logger.error("handler.timeout", message_id=msg.id)
            raise

        finally:
            # 9. Transition back to IDLE
            await self.state_machine.transition(BridgeState.IDLE)
            self.logger.debug("handler.state", state=self.state_machine.current_state.value)

        # 10. Return msg with extracted answer
        return msg

    # ------------------------------------------------------------------ #
    #  Private helpers                                                     #
    # ------------------------------------------------------------------ #

    async def _wait_for_idle(self) -> None:
        """Block until the bridge state machine reports IDLE."""
        while self.state_machine.current_state != BridgeState.IDLE:
            self.logger.debug(
                "handler.waiting",
                current_state=self.state_machine.current_state.value,
            )
            await asyncio.sleep(self.config.poll_interval)

    async def _poll_for_done(self, sent_message: str, timeout: int) -> str:
        """Poll tmux pane until the answer is extractable or *timeout* expires.

        Loop:
            capture pane → check idle → extract answer → return or sleep.

        Returns the extracted answer text.

        Raises MessageTimeoutError if *timeout* seconds elapse without result.
        """
        start = asyncio.get_event_loop().time()

        while True:
            elapsed = asyncio.get_event_loop().time() - start
            if elapsed > timeout:
                raise MessageTimeoutError(
                    f"No answer received within {timeout}s for: {sent_message[:80]}"
                )

            pane_text = await self.tmux.capture_pane()

            # Check if bridge is idle and Done marker is present
            if self.extractor.is_idle(pane_text):
                answer = self.extractor.extract_answer(pane_text, sent_message)
                if answer is not None:
                    return answer

            await asyncio.sleep(self.config.poll_interval)
