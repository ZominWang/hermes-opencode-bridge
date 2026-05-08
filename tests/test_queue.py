import asyncio

import pytest

from bridge.queue import MessageQueue, QueueFullError
from bridge.types import Message


def make_msg(sender_id: str = "u1", content: str = "hello", msg_id: str | None = None) -> Message:
    """Test helper to create a Message quickly."""
    if msg_id is None:
        import uuid
        msg_id = str(uuid.uuid4())[:8]
    return Message(id=msg_id, sender_id=sender_id, chat_id="c1", platform="test", content=content)


# ── FIFO ordering ──────────────────────────────────────────────

async def test_fifo_ordering() -> None:
    q = MessageQueue()
    m1 = make_msg(content="first")
    m2 = make_msg(content="second")

    await q.enqueue(m1)
    await q.enqueue(m2)

    assert (await q.dequeue()) is m1
    assert (await q.dequeue()) is m2


# ── Queue full ─────────────────────────────────────────────────

async def test_queue_full() -> None:
    q = MessageQueue(max_size=2)
    await q.enqueue(make_msg())
    await q.enqueue(make_msg())

    with pytest.raises(QueueFullError):
        await q.enqueue(make_msg())


async def test_queue_full_no_corruption() -> None:
    q = MessageQueue(max_size=2)
    await q.enqueue(make_msg(content="a"))
    await q.enqueue(make_msg(content="b"))

    with pytest.raises(QueueFullError):
        await q.enqueue(make_msg(content="c"))

    assert q.size() == 2


# ── Empty queue ────────────────────────────────────────────────

async def test_empty_queue() -> None:
    q = MessageQueue()
    assert q.is_empty() is True
    assert q.peek() is None


# ── Concurrent enqueue ─────────────────────────────────────────

async def test_concurrent_enqueue() -> None:
    q = MessageQueue()
    m1 = make_msg(content="first")
    m2 = make_msg(content="second")

    async def put(msg: Message) -> None:
        await q.enqueue(msg)

    await asyncio.gather(put(m1), put(m2))

    assert (await q.dequeue()) is m1
    assert (await q.dequeue()) is m2


# ── Queue status ───────────────────────────────────────────────

async def test_queue_status() -> None:
    q = MessageQueue(max_size=50)
    await q.enqueue(make_msg())

    status = q.queue_status()
    assert status.keys() == {"size", "max_size", "is_empty", "is_full"}
    assert status["size"] == 1
    assert status["max_size"] == 50
    assert status["is_empty"] is False
    assert status["is_full"] is False


# ── Dequeue blocks on empty ────────────────────────────────────

async def test_dequeue_empty_blocks() -> None:
    q = MessageQueue()

    with pytest.raises(asyncio.TimeoutError):
        await asyncio.wait_for(q.dequeue(), timeout=0.1)
