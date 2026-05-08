"""Tests for bridge.service — BridgeService lifecycle and event loop."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from bridge.config import BridgeConfig
from bridge.service import BridgeService
from bridge.types import Message, MessageStatus


@pytest.fixture
def config():
    return BridgeConfig(poll_interval=0.01)


@pytest.fixture
def service(config):
    """Create a BridgeService with health mocked to avoid real HTTP server."""
    svc = BridgeService(config)
    svc.health.start = AsyncMock()
    svc.health.stop = AsyncMock()
    return svc


@pytest.fixture
def sample_message():
    return Message(
        id="msg-1",
        sender_id="user-1",
        chat_id="chat-1",
        platform="test",
        content="hello",
    )


# --------------------------------------------------------------------------- #
#  Tests                                                                      #
# --------------------------------------------------------------------------- #


def test_service_init(service, config):
    """BridgeService initialises all components correctly."""
    assert service.config is config
    assert service.queue is not None
    assert service.tmux is not None
    assert service.extractor is not None
    assert service.state_machine is not None
    assert service.handler is not None
    assert service.hermes_client is not None
    assert service.health is not None
    assert service._running is False
    assert service._start_time is None


async def test_service_start_stop(service):
    """Starting the service calls health.start; stopping calls health.stop."""
    await service.start()
    service.health.start.assert_awaited_once()
    assert service._running is True
    assert service._start_time is not None

    await service.stop()
    service.health.stop.assert_awaited_once()
    assert service._running is False
    assert service._start_time is None


async def test_service_send_message(service, sample_message):
    """send_message enqueues, waits for processing, and returns the result."""
    async def mock_handle(msg):
        msg.status = MessageStatus.DONE
        msg.answer = "the response"
        return msg

    service.handler.handle_message = AsyncMock(side_effect=mock_handle)
    service.hermes_client.send_message = AsyncMock(return_value=True)
    service.hermes_client.receive_messages = AsyncMock(return_value=[])

    await service.start()

    result = await service.send_message(sample_message)

    assert result.status == MessageStatus.DONE
    assert result.answer == "the response"
    service.handler.handle_message.assert_awaited()
    service.hermes_client.send_message.assert_awaited()
    assert service.queue.is_empty()

    await service.stop()


async def test_service_status(service):
    """status() returns a dict with all required keys."""
    s = service.status()
    assert set(s.keys()) == {
        "running", "state", "queue_size", "uptime", "tmux_session", "health_port",
    }
    assert s["running"] is False
    assert s["state"] == "IDLE"
    assert s["queue_size"] == 0
    assert s["tmux_session"] == "opencode"
    assert s["health_port"] == 8699


async def test_service_poll_loop_processes_queue(service):
    """The poll loop dequeues and processes messages received via receive_messages."""
    incoming = Message(
        id="in-1", sender_id="ext", chat_id="chat-ext", platform="telegram",
        content="hi from outside",
    )

    async def mock_handle(msg):
        msg.status = MessageStatus.DONE
        msg.answer = "reply"
        return msg

    service.handler.handle_message = AsyncMock(side_effect=mock_handle)
    service.hermes_client.send_message = AsyncMock(return_value=True)

    call_count = 0

    async def mock_receive():
        nonlocal call_count
        call_count += 1
        if call_count == 1:
            return [incoming]
        # After delivering once, stop the loop
        service._running = False
        return []

    service.hermes_client.receive_messages = AsyncMock(side_effect=mock_receive)

    await service.start()

    # Let the poll loop run to completion
    if service._poll_task is not None:
        try:
            await asyncio.wait_for(service._poll_task, timeout=2)
        except asyncio.TimeoutError:
            pass

    service.handler.handle_message.assert_awaited()
    service.hermes_client.send_message.assert_awaited()
    assert service.queue.is_empty()


async def test_service_graceful_shutdown(config):
    """stop() drains the queue and shuts down health."""
    svc = BridgeService(config)
    svc.health.start = AsyncMock()
    svc.health.stop = AsyncMock()

    msg1 = Message(id="m1", sender_id="u", chat_id="c", platform="p", content="x")
    msg2 = Message(id="m2", sender_id="u", chat_id="c", platform="p", content="y")

    await svc.queue.enqueue(msg1)
    await svc.queue.enqueue(msg2)
    assert svc.queue.size() == 2

    svc._running = True
    await svc.stop()

    assert svc.queue.is_empty()
    svc.health.stop.assert_awaited_once()
    assert svc._running is False
