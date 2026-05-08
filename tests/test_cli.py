"""Tests for the hb CLI entry point."""

import json
import subprocess

from bridge.cli import PID_FILE


def _hb(*args: str) -> subprocess.CompletedProcess[str]:
    """Run the hb CLI and return the completed process."""
    return subprocess.run(
        ["uv", "run", "hb", *args],
        capture_output=True,
        text=True,
    )


def test_help():
    """hb --help prints usage with subcommands."""
    result = _hb("--help")
    assert result.returncode == 0
    assert "usage: hb" in result.stdout
    assert "start" in result.stdout
    assert "stop" in result.stdout
    assert "status" in result.stdout
    assert "send" in result.stdout
    assert "queue" in result.stdout


def test_version():
    """hb --version prints the version string."""
    result = _hb("--version")
    assert result.returncode == 0
    assert "0.1.0" in result.stdout


def test_status_stopped():
    """hb status reports stopped when no PID file exists."""
    if PID_FILE.exists():
        PID_FILE.unlink()

    result = _hb("status")
    assert result.returncode == 0
    data = json.loads(result.stdout)
    assert data["status"] == "stopped"
    assert data["pid"] is None


def test_status_running():
    """hb status reports running when a valid PID exists."""
    import os

    if PID_FILE.exists():
        PID_FILE.unlink()

    pid = os.getpid()
    try:
        PID_FILE.write_text(str(pid))
        result = _hb("status")
        assert result.returncode == 0
        data = json.loads(result.stdout)
        assert data["status"] == "running"
        assert data["pid"] == pid
    finally:
        if PID_FILE.exists():
            PID_FILE.unlink()


def test_send():
    """hb send <message> prints the message text."""
    result = _hb("send", "hello world")
    assert result.returncode == 0
    assert "Sending: hello world" in result.stdout


def test_queue():
    """hb queue prints queue stub."""
    result = _hb("queue")
    assert result.returncode == 0
    assert "0 messages" in result.stdout


def test_no_subcommand():
    """hb with no subcommand prints help and exits 1."""
    result = _hb()
    assert result.returncode == 1
    assert "usage: hb" in result.stdout or "usage" in result.stderr


def test_start_stop_cycle():
    """hb start creates PID file; hb stop removes it."""
    if PID_FILE.exists():
        PID_FILE.unlink()

    result_start = _hb("start")
    assert result_start.returncode == 0
    assert "Bridge starting..." in result_start.stdout
    assert PID_FILE.exists()

    result_stop = _hb("stop")
    assert result_stop.returncode == 0
    assert "Bridge stopping..." in result_stop.stdout
    assert not PID_FILE.exists()
