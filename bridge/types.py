from dataclasses import dataclass, field
from enum import Enum
import time


class MessageStatus(str, Enum):
    QUEUED = "QUEUED"
    SENDING = "SENDING"
    WAITING = "WAITING"
    CLARIFICATION_NEEDED = "CLARIFICATION_NEEDED"
    DONE = "DONE"
    FAILED = "FAILED"


class BridgeState(str, Enum):
    IDLE = "IDLE"
    BUSY = "BUSY"
    WAITING_CLARIFICATION = "WAITING_CLARIFICATION"
    ERROR = "ERROR"
    RECOVERING = "RECOVERING"


@dataclass
class Message:
    id: str
    sender_id: str
    chat_id: str
    platform: str
    content: str
    timestamp: float = field(default_factory=time.time)
    status: MessageStatus = MessageStatus.QUEUED
    answer: str | None = field(default=None)
