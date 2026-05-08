"""Tmux session manager for the Hermes-OpenCode bridge.

Manages tmux sessions via asyncio subprocess calls — create, kill, send-keys,
capture-pane, health checks.

Key constraints (from ~/.hermes/docs/opencode-tmux-relay/):
- NEVER use ``bash -ic`` wrapper (causes tmux to exit when opencode exits)
- NEVER use ``-L`` custom socket (always default socket /tmp/tmux-1000/default)
- NEVER send Ctrl+C (crashes tmux server in WSL)
- Clean stale sockets with ``rm -rf /tmp/tmux-*`` before creation
- Startup: empty session → sleep 3 → send-keys → sleep 8
"""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path


class TmuxError(Exception):
    """Raised when a tmux operation fails."""


def _clean_stale_sockets() -> None:
    for path in Path("/tmp").glob("tmux-*"):
        try:
            if path.is_dir():
                shutil.rmtree(path)
            else:
                path.unlink()
        except OSError:
            pass


class TmuxManager:
    """Manage tmux sessions for OpenCode relay.

    Parameters
    ----------
    session_name:
        Tmux session name.  Default ``"opencode"``.
    """

    def __init__(self, session_name: str = "opencode") -> None:
        self.session_name = session_name

    async def _run_tmux(
        self, *args: str, check: bool = True
    ) -> tuple[int, str, str]:
        cmd = ("tmux",) + args
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if check and proc.returncode != 0:
            raise TmuxError(
                f"tmux command failed (rc={proc.returncode}): {' '.join(cmd)}\n"
                f"{stderr.decode().strip()}"
            )
        return proc.returncode or -1, stdout.decode(), stderr.decode()

    async def session_exists(self) -> bool:
        rc, _, _ = await self._run_tmux(
            "has-session", "-t", self.session_name, check=False
        )
        return rc == 0

    async def create_session(
        self,
        workdir: str | None = None,
        opencode_cmd: str = "opencode",
    ) -> None:
        if not await self.is_server_alive():
            _clean_stale_sockets()

        await self._run_tmux("new-session", "-d", "-s", self.session_name)
        await asyncio.sleep(3)

        parts = ["export TERM=xterm-256color"]
        if workdir:
            parts.append(f"cd {workdir}")
        parts.append(opencode_cmd)
        cmd_str = " && ".join(parts)

        await self._run_tmux(
            "send-keys", "-t", self.session_name, cmd_str, "Enter"
        )
        await asyncio.sleep(8)

    async def kill_session(self) -> None:
        await self._run_tmux("kill-session", "-t", self.session_name)

    async def send_keys(self, text: str) -> None:
        await self._run_tmux(
            "send-keys", "-t", self.session_name, text, "Enter"
        )

    async def capture_pane(self, lines: int = 200) -> str:
        _, stdout, _ = await self._run_tmux(
            "capture-pane",
            "-t",
            self.session_name,
            "-p",
            "-S",
            f"-{lines}",
        )
        return stdout

    async def is_server_alive(self) -> bool:
        _, _, stderr = await self._run_tmux("list-sessions", check=False)
        stderr_text = stderr.strip()
        if "no server running" in stderr_text:
            return False
        if "error connecting" in stderr_text:
            return False
        return True

    async def session_health_check(self) -> dict:
        exists = await self.session_exists()
        server_alive = await self.is_server_alive()
        pane_lines = 0
        pane_sample = ""

        if exists:
            try:
                content = await self.capture_pane()
                pane_lines = content.count("\n") + (1 if content else 0)
                pane_sample = content[:200]
            except TmuxError:
                pass

        return {
            "exists": exists,
            "server_alive": server_alive,
            "pane_lines": pane_lines,
            "pane_sample": pane_sample,
        }
