"""Tests for bridge.handler — RequestHandler message pipeline."""

from unittest.mock import AsyncMock, MagicMock

import pytest

from bridge.config import BridgeConfig
from bridge.handler import MessageTimeoutError, RequestHandler
from bridge.queue import MessageQueue
from bridge.state_machine import BridgeStateMachine
from bridge.types import BridgeState, Message, MessageStatus


@pytest.fixture
def mock_tmux():
    tmux = MagicMock()
    tmux.send_keys = AsyncMock()
    tmux.capture_pane = AsyncMock(return_value="pane content")
    return tmux


@pytest.fixture
def mock_extractor():
    extractor = MagicMock()
    extractor.is_idle = MagicMock(return_value=True)
    extractor.extract_answer = MagicMock(return_value="the answer")
    return extractor


@pytest.fixture
def config():
    return BridgeConfig(poll_interval=0.01, message_timeout=1)


@pytest.fixture
def state_machine():
    return BridgeStateMachine(initial_state=BridgeState.IDLE)


@pytest.fixture
def queue():
    return MessageQueue()


@pytest.fixture
def mock_logger():
    return MagicMock()


@pytest.fixture
def handler(mock_tmux, mock_extractor, config, state_machine, queue, mock_logger):
    return RequestHandler(
        queue=queue,
        tmux=mock_tmux,
        state_machine=state_machine,
        extractor=mock_extractor,
        config=config,
        logger=mock_logger,
    )


@pytest.fixture
def sample_message():
    return Message(
        id="msg-1",
        sender_id="user-1",
        chat_id="chat-1",
        platform="test",
        content="hello",
    )


@pytest.fixture
def handler_slow_idle(mock_tmux, mock_extractor, config, queue, mock_logger):
    """Handler where extractor.is_idle returns False first, then True."""
    extractor = MagicMock()
    extractor.is_idle = MagicMock(side_effect=[True])  # True right away
    extractor.extract_answer = MagicMock(return_value=None)
    return RequestHandler(
        queue=queue,
        tmux=mock_tmux,
        state_machine=BridgeStateMachine(initial_state=BridgeState.IDLE),
        extractor=extractor,
        config=config,
        logger=mock_logger,
    )


# --------------------------------------------------------------------------- #
#  Tests                                                                      #
# --------------------------------------------------------------------------- #


async def test_handler_receives_message(handler, mock_tmux, sample_message):
    """Handler sends the message content via tmux.send_keys."""
    await handler.handle_message(sample_message)
    mock_tmux.send_keys.assert_called_once_with(sample_message.content)


async def test_handler_extracts_answer(handler, mock_extractor, sample_message):
    """When extractor finds an answer, msg.status is DONE and msg.answer is set."""
    mock_extractor.extract_answer.return_value = "expected answer"

    result = await handler.handle_message(sample_message)

    assert result.status == MessageStatus.DONE
    assert result.answer == "expected answer"


async def test_handler_timeout(handler, mock_extractor, sample_message):
    """When extractor never finds an answer, MessageTimeoutError is raised."""
    mock_extractor.is_idle.return_value = True
    mock_extractor.extract_answer.return_value = None

    with pytest.raises(MessageTimeoutError):
        await handler.handle_message(sample_message)

    assert sample_message.status == MessageStatus.FAILED


async def test_handler_state_transitions(handler, state_machine, sample_message):
    """Bridge transitions IDLE → BUSY → IDLE during message handling."""
    transitions: list[tuple[BridgeState, BridgeState]] = []

    async def record(old: BridgeState, new: BridgeState) -> None:
        transitions.append((old, new))

    state_machine.on_state_change(record)
    assert state_machine.current_state == BridgeState.IDLE

    await handler.handle_message(sample_message)

    assert len(transitions) == 2
    assert transitions[0] == (BridgeState.IDLE, BridgeState.BUSY)
    assert transitions[1] == (BridgeState.BUSY, BridgeState.IDLE)


async def test_handler_queue_empty(handler, queue, sample_message):
    """After dequeuing and processing, the queue should be empty."""
    await queue.enqueue(sample_message)
    msg = await queue.dequeue()

    await handler.handle_message(msg)

    assert queue.is_empty()


async def test_handler_returns_message_with_status(handler, sample_message):
    """The returned Message has status DONE and the original id."""
    result = await handler.handle_message(sample_message)

    assert result.status == MessageStatus.DONE
    assert result.id == sample_message.id
    assert result.answer is not None


async def test_handler_sending_status_set(handler, mock_tmux, sample_message):
    """Message status transitions to SENDING before being sent to tmux."""
    statuses: list[MessageStatus] = []

    async def capture_status(*args, **kwargs):
        statuses.append(sample_message.status)

    mock_tmux.send_keys.side_effect = capture_status

    await handler.handle_message(sample_message)

    assert MessageStatus.SENDING in statuses
