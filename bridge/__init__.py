"""Hermes-OpenCode Bridge — async bridge service between Hermes Gateway and OpenCode."""

__version__ = "0.1.0"

from bridge.types import Message, MessageStatus, BridgeState
from bridge.config import BridgeConfig, config_from_env
from bridge.service import BridgeService

__all__ = [
    "__version__",
    "Message",
    "MessageStatus",
    "BridgeState",
    "BridgeConfig",
    "config_from_env",
    "BridgeService",
]
