"""HermesClient — async bridge to Hermes CLI for sending/receiving messages."""

import asyncio
import os
import shlex
from pathlib import Path
from bridge.config import BridgeConfig
from bridge.logging import get_logger
from bridge.types import Message

logger = get_logger(__name__)


class HermesError(Exception):
    """Raised when the Hermes CLI fails to execute or returns non-zero."""


class HermesClient:
    """Async client that invokes the Hermes CLI for messaging operations."""

    def __init__(self, config: BridgeConfig) -> None:
        self._config = config

    @property
    def cli_path(self) -> Path:
        """Resolve the hermes_cli_path from config, expanding ``~`` to the home directory."""
        raw = self._config.hermes_cli_path
        expanded = os.path.expanduser(raw)
        return Path(expanded)

    async def is_cli_available(self) -> bool:
        """Return True if the hermes CLI path exists and is executable."""
        path = self.cli_path
        return path.exists() and os.access(path, os.X_OK)

    async def send_message(self, platform: str, chat_id: str, content: str) -> bool:
        """Send a message via Hermes CLI.

        Returns True on success.  Raises :exc:`HermesError` when the CLI returns
        non-zero or the subprocess fails for any other reason.
        """
        cmd: list[str] = [
            str(self.cli_path),
            "message",
            "send",
            "--platform",
            platform,
            "--chat-id",
            chat_id,
            "--content",
            shlex.quote(content),
        ]

        logger.info(
            "hermes_cli.send.start",
            platform=platform,
            chat_id=chat_id,
        )

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
            stdout, stderr = await proc.communicate()

            if proc.returncode != 0:
                err = stderr.decode().strip() if stderr else "(no stderr)"
                logger.error(
                    "hermes_cli.send.failed",
                    platform=platform,
                    chat_id=chat_id,
                    returncode=proc.returncode,
                    stderr=err[:500],
                )
                raise HermesError(
                    f"Hermes CLI exited with {proc.returncode}: {err[:200]}"
                )

            logger.info(
                "hermes_cli.send.ok",
                platform=platform,
                chat_id=chat_id,
            )
            return True

        except FileNotFoundError:
            logger.error(
                "hermes_cli.not_found",
                cli_path=str(self.cli_path),
            )
            raise HermesError(f"Hermes CLI not found at {self.cli_path}")

        except HermesError:
            raise

        except Exception as exc:
            logger.error(
                "hermes_cli.send.exception",
                platform=platform,
                chat_id=chat_id,
                error=str(exc),
            )
            raise HermesError(
                f"Unexpected error running Hermes CLI: {exc}"
            ) from exc

    async def receive_messages(self) -> list[Message]:
        """Return a list of incoming messages from Hermes.

        Currently returns an empty list — the relay-file mechanism is not yet
        implemented.
        """
        return []
