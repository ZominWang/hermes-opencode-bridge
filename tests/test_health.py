import asyncio
import socket

import aiohttp
import pytest

from bridge.health import HealthServer


def _unused_port() -> int:
    """Return an unused port number for testing."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
async def health_server():
    """Start health server on an ephemeral port, yield it, then stop."""
    server = HealthServer(port=_unused_port())
    await server.start()
    yield server
    await server.stop()


@pytest.fixture
def server_url(health_server: HealthServer) -> str:
    return f"http://127.0.0.1:{health_server.port}"


async def test_health_returns_json(server_url: str) -> None:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{server_url}/health") as resp:
            assert resp.status == 200
            data = await resp.json()

    assert data["status"] == "ok"
    assert "bridge_state" in data
    assert data["queue_size"] == 0
    assert "uptime" in data
    assert data["tmux_session"] == "opencode"


async def test_health_ready_ok(server_url: str) -> None:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{server_url}/health/ready") as resp:
            assert resp.status == 200
            data = await resp.json()
            assert data["ready"] is True


async def test_health_live(server_url: str) -> None:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{server_url}/health/live") as resp:
            assert resp.status == 200
            text = await resp.text()
            assert text == "alive"


async def test_health_uptime_increases(server_url: str) -> None:
    async with aiohttp.ClientSession() as session:
        async with session.get(f"{server_url}/health") as resp:
            data1 = await resp.json()
        await asyncio.sleep(1.1)
        async with session.get(f"{server_url}/health") as resp:
            data2 = await resp.json()

    assert data2["uptime"] >= data1["uptime"] + 1.0


async def test_health_stop_server() -> None:
    server = HealthServer(port=_unused_port())
    await server.start()
    port = server.port
    await server.stop()

    with pytest.raises(aiohttp.ClientConnectorError):
        async with aiohttp.ClientSession() as session:
            async with session.get(
                f"http://127.0.0.1:{port}/health",
                timeout=aiohttp.ClientTimeout(total=2),
            ):
                pass
