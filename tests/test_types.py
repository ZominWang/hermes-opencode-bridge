"""Tests for bridge/types.py — Message dataclass, enums."""

import dataclasses
import time

import pytest

from bridge.types import Message, MessageStatus, BridgeState


class TestMessageCreation:
    """test_message_creation: create Message with required fields."""

    def test_message_creation(self):
        msg = Message(
            id="msg-001",
            sender_id="user-42",
            chat_id="chat-7",
            platform="wechat",
            content="Hello, world!",
        )
        assert msg.id == "msg-001"
        assert msg.sender_id == "user-42"
        assert msg.chat_id == "chat-7"
        assert msg.platform == "wechat"
        assert msg.content == "Hello, world!"


class TestMessageDefaults:
    """test_message_defaults: timestamp auto-set, status defaults to QUEUED."""

    def test_message_defaults(self):
        before = time.time()
        msg = Message(
            id="msg-002",
            sender_id="user-99",
            chat_id="chat-1",
            platform="telegram",
            content="ping",
        )
        after = time.time()
        # timestamp is auto-set near now
        assert before - 1 <= msg.timestamp <= after + 1
        # status defaults to QUEUED
        assert msg.status == MessageStatus.QUEUED


class TestMessageSerialization:
    """test_message_serialization: dataclasses.asdict() round-trip."""

    def test_message_serialization(self):
        msg = Message(
            id="msg-003",
            sender_id="user-10",
            chat_id="chat-10",
            platform="discord",
            content="serialize me",
            timestamp=1234567890.0,
            status=MessageStatus.SENDING,
        )
        d = dataclasses.asdict(msg)
        assert d["id"] == "msg-003"
        assert d["sender_id"] == "user-10"
        assert d["chat_id"] == "chat-10"
        assert d["platform"] == "discord"
        assert d["content"] == "serialize me"
        assert d["timestamp"] == 1234567890.0
        assert d["status"] == "SENDING"

        # Round-trip: reconstruct from dict
        msg2 = Message(**d)
        assert msg == msg2


class TestStatusTransitions:
    """test_status_transitions: all valid transitions work."""

    def test_status_transitions(self):
        msg = Message(
            id="msg-004",
            sender_id="user-x",
            chat_id="chat-x",
            platform="wechat",
            content="transition test",
        )
        # QUEUED → SENDING
        assert msg.status == MessageStatus.QUEUED
        msg.status = MessageStatus.SENDING
        assert msg.status == MessageStatus.SENDING

        # SENDING → WAITING
        msg.status = MessageStatus.WAITING
        assert msg.status == MessageStatus.WAITING

        # WAITING → CLARIFICATION_NEEDED
        msg.status = MessageStatus.CLARIFICATION_NEEDED
        assert msg.status == MessageStatus.CLARIFICATION_NEEDED

        # CLARIFICATION_NEEDED → WAITING (back to waiting after clarification)
        msg.status = MessageStatus.WAITING
        assert msg.status == MessageStatus.WAITING

        # WAITING → DONE
        msg.status = MessageStatus.DONE
        assert msg.status == MessageStatus.DONE

        # Test FAILED from any state
        msg2 = Message(
            id="msg-005",
            sender_id="user-y",
            chat_id="chat-y",
            platform="wechat",
            content="fail test",
        )
        msg2.status = MessageStatus.SENDING
        msg2.status = MessageStatus.FAILED
        assert msg2.status == MessageStatus.FAILED

        # All enum values present
        all_values = {e.value for e in MessageStatus}
        assert all_values == {"QUEUED", "SENDING", "WAITING", "CLARIFICATION_NEEDED", "DONE", "FAILED"}


class TestBridgeState:
    """BridgeState enum values."""

    def test_bridge_state_values(self):
        all_values = {e.value for e in BridgeState}
        assert all_values == {"IDLE", "BUSY", "WAITING_CLARIFICATION", "ERROR", "RECOVERING"}
