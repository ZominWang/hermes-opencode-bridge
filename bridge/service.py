"""BridgeService — main event loop tying all components together.

Pure asyncio, no threads or processes.  Orchestrates message polling,
queue processing, health endpoint, and graceful shutdown.
"""

from __future__ import annotations

import asyncio
import signal
import time
from typing import TYPE_CHECKING

from bridge.extractor import AnswerExtractor
from bridge.handler import MessageTimeoutError, RequestHandler
from bridge.hermes_client import HermesClient
from bridge.health import HealthServer
from bridge.logging import get_logger
from bridge.queue import MessageQueue
from bridge.state_machine import BridgeStateMachine
from bridge.tmux import TmuxManager
from bridge.types import BridgeState, Message

if TYPE_CHECKING:
    from bridge.config import BridgeConfig

logger = get_logger(__name__)


class BridgeService:
    """Main service tying all bridge components together.

    Manages the lifecycle: start → poll loop → stop with graceful shutdown.
    """

    def __init__(self, config: BridgeConfig) -> None:
        self.config = config
        self.logger = get_logger("bridge.service")

        self.queue = MessageQueue(max_size=config.max_queue_size)
        self.tmux = TmuxManager(session_name=config.tmux_session)
        self.extractor = AnswerExtractor
        self.state_machine = BridgeStateMachine(initial_state=BridgeState.IDLE)
        self.handler = RequestHandler(
            queue=self.queue,
            tmux=self.tmux,
            state_machine=self.state_machine,
            extractor=self.extractor,
            config=config,
            logger=self.logger,
        )
        self.hermes_client = HermesClient(config=config)
        self.health = HealthServer(port=config.webhook_port)

        self._running = False
        self._start_time: float | None = None
        self._poll_task: asyncio.Task[None] | None = None
        self._pending_events: dict[str, asyncio.Event] = {}

    # ------------------------------------------------------------------ #
    #  Lifecycle                                                          #
    # ------------------------------------------------------------------ #

    async def start(self) -> None:
        """Start the health server and the message polling loop."""
        self._running = True
        self._start_time = time.monotonic()

        await self.health.start()

        self._poll_task = asyncio.create_task(self._poll_loop())

        self.logger.info("bridge.started")

    async def stop(self) -> None:
        """Stop the polling loop, drain pending messages, and shut down health."""
        self._running = False

        # Cancel poll task
        if self._poll_task is not None and not self._poll_task.done():
            self._poll_task.cancel()
            try:
                await self._poll_task
            except asyncio.CancelledError:
                pass
            self._poll_task = None

        # Drain pending queue
        while not self.queue.is_empty():
            try:
                await self.queue.dequeue()
            except Exception:
                pass

        await self.health.stop()

        self._start_time = None
        self.logger.info("bridge.stopped")

    # ------------------------------------------------------------------ #
    #  Poll loop                                                          #
    # ------------------------------------------------------------------ #

    async def _poll_loop(self) -> None:
        """Main polling loop: receive messages, process queue when idle."""
        while self._running:
            try:
                # Check for new messages from Hermes
                messages = await self.hermes_client.receive_messages()
                for msg in messages:
                    try:
                        await self.queue.enqueue(msg)
                    except Exception:
                        self.logger.exception("poll_loop.enqueue_error", message_id=msg.id)

                # Process queue if idle
                if (
                    not self.queue.is_empty()
                    and self.state_machine.current_state == BridgeState.IDLE
                ):
                    msg = await self.queue.dequeue()
                    await self._process_one(msg)

            except asyncio.CancelledError:
                raise
            except Exception:
                self.logger.exception("poll_loop.error")

            await asyncio.sleep(self.config.poll_interval)

    async def _process_one(self, msg: Message) -> None:
        """Process a single message through handler and send response."""
        try:
            result = await self.handler.handle_message(msg)

            # Send response via Hermes
            response_content = result.answer or result.content or ""
            await self.hermes_client.send_message(
                platform=result.platform,
                chat_id=result.chat_id,
                content=response_content,
            )

        except MessageTimeoutError:
            self.logger.error("process.timeout", message_id=msg.id)
        except Exception:
            self.logger.exception("process.error", message_id=msg.id)
        finally:
            # Signal any waiter
            event = self._pending_events.pop(msg.id, None)
            if event is not None:
                event.set()

    # ------------------------------------------------------------------ #
    #  Public API                                                         #
    # ------------------------------------------------------------------ #

    async def send_message(self, msg: Message) -> Message:
        """Enqueue a message and wait for it to be processed.

        Returns the message with its status updated (DONE or FAILED).
        """
        event = asyncio.Event()
        self._pending_events[msg.id] = event

        await self.queue.enqueue(msg)

        await event.wait()

        return msg

    def status(self) -> dict:
        """Return a snapshot of the current service status."""
        return {
            "running": self._running,
            "state": self.state_machine.current_state.value,
            "queue_size": self.queue.size(),
            "uptime": time.monotonic() - self._start_time if self._start_time else 0.0,
            "tmux_session": self.config.tmux_session,
            "health_port": self.health.port,
        }

    # ------------------------------------------------------------------ #
    #  Signal handling                                                    #
    # ------------------------------------------------------------------ #

    def _register_signals(self) -> None:
        """Register SIGTERM / SIGINT handlers on the running loop."""
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, self._make_signal_handler(sig, loop))
            except NotImplementedError:
                # Signal handling not supported on this platform
                self.logger.warning("signal.not_supported", signal=sig.name)

    def _make_signal_handler(self, sig: signal.Signals, loop: asyncio.AbstractEventLoop):
        """Return a callable that triggers graceful shutdown."""

        def handler() -> None:
            self.logger.info("signal.received", signal=sig.name)
            asyncio.ensure_future(self._signal_shutdown(loop))

        return handler

    async def _signal_shutdown(self, loop: asyncio.AbstractEventLoop) -> None:
        """Perform graceful shutdown, then stop the event loop."""
        await self.stop()
        loop.stop()
