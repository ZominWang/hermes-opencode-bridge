"""Lightweight HTTP health-check server for hermes-opencode-bridge."""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from aiohttp import web

if TYPE_CHECKING:
    from aiohttp.web import Request, Response


class HealthServer:
    """Exposes /health, /health/ready, /health/live on a configurable port."""

    def __init__(self, port: int = 8699) -> None:
        self.port = port
        self._start_time: float | None = None
        self._bridge_state: str = "IDLE"
        self._queue_size: int = 0
        self._tmux_session: str = "opencode"

        self._app = web.Application()
        self._runner: web.AppRunner | None = None
        self._setup_routes()

    # ── Route registration ───────────────────────────────────────

    def _setup_routes(self) -> None:
        self._app.router.add_get("/health", self._handle_health)
        self._app.router.add_get("/health/ready", self._handle_ready)
        self._app.router.add_get("/health/live", self._handle_live)

    # ── Mutable state (for integration with other components) ────

    @property
    def bridge_state(self) -> str:
        return self._bridge_state

    @bridge_state.setter
    def bridge_state(self, value: str) -> None:
        self._bridge_state = value

    @property
    def queue_size(self) -> int:
        return self._queue_size

    @queue_size.setter
    def queue_size(self, value: int) -> None:
        self._queue_size = value

    @property
    def uptime(self) -> float:
        if self._start_time is None:
            return 0.0
        return time.monotonic() - self._start_time

    # ── Handlers ─────────────────────────────────────────────────

    async def _handle_health(self, _request: Request) -> Response:
        return web.json_response(
            {
                "status": "ok",
                "bridge_state": self._bridge_state,
                "queue_size": self._queue_size,
                "uptime": self.uptime,
                "tmux_session": self._tmux_session,
            }
        )

    async def _handle_ready(self, _request: Request) -> Response:
        if self._start_time is not None:
            return web.json_response({"ready": True})
        return web.json_response({"ready": False}, status=503)

    @staticmethod
    async def _handle_live(_request: Request) -> Response:
        return web.Response(text="alive", status=200)

    # ── Lifecycle ────────────────────────────────────────────────

    async def start(self) -> None:
        """Create and start the aiohttp server."""
        self._start_time = time.monotonic()
        self._runner = web.AppRunner(self._app)
        await self._runner.setup()
        site = web.TCPSite(self._runner, "127.0.0.1", self.port)
        await site.start()
        # Resolve actual port when ephemeral (0) was requested
        if self.port == 0 and site._server is not None:
            sockets = site._server.sockets  # type: ignore[union-attr,attr-defined]  # noqa: SLF001
            if sockets:
                self.port = sockets[0].getsockname()[1]

    async def stop(self) -> None:
        """Gracefully shut down the server."""
        if self._runner is not None:
            await self._runner.cleanup()
        self._start_time = None
