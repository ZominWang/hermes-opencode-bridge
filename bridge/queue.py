"""FIFO message queue for the Hermes-OpenCode bridge."""

import asyncio

from bridge.types import Message


class QueueFullError(Exception):
    """Raised when attempting to enqueue into a full queue."""


class MessageQueue:
    """Thread-unsafe, asyncio-based FIFO queue for Messages."""

    def __init__(self, max_size: int = 100) -> None:
        self._max_size = max_size
        self._queue: asyncio.Queue[Message] = asyncio.Queue(maxsize=max_size)

    async def enqueue(self, msg: Message) -> None:
        """Add a message to the queue.

        Raises QueueFullError if the queue is at capacity.
        """
        if self._queue.full():
            raise QueueFullError("Queue is full")
        await self._queue.put(msg)

    async def dequeue(self) -> Message:
        """Remove and return the next message, waiting if empty."""
        return await self._queue.get()

    def peek(self) -> Message | None:
        """Return the next message without removing it, or None if empty."""
        if self._queue.empty():
            return None
        # asyncio.Queue has no public peek — access internal deque
        return self._queue._queue[0]  # type: ignore[attr-defined]  # noqa: SLF001

    def size(self) -> int:
        """Return the current number of messages in the queue."""
        return self._queue.qsize()

    def is_empty(self) -> bool:
        """Return True if the queue has no messages."""
        return self._queue.empty()

    def is_full(self) -> bool:
        """Return True if the queue is at capacity."""
        return self._queue.full()

    def queue_status(self) -> dict:
        """Return a dict summarising the current queue state."""
        return {
            "size": self.size(),
            "max_size": self._max_size,
            "is_empty": self.is_empty(),
            "is_full": self.is_full(),
        }
