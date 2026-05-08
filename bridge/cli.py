"""CLI entry point for the hermes-opencode-bridge."""

import argparse
import json
import os
import sys
from pathlib import Path

PID_FILE = Path("/tmp/bridge.pid")
VERSION = "0.1.0"


def _pid_exists(pid: int) -> bool:
    """Check whether a process with the given PID exists."""
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def cmd_start(_args: argparse.Namespace) -> None:
    """Handle the 'start' subcommand."""
    print("Bridge starting...")
    pid = os.getpid()
    try:
        PID_FILE.write_text(str(pid))
    except PermissionError:
        print(f"Permission denied: cannot write to {PID_FILE}", file=sys.stderr)
        sys.exit(1)


def cmd_stop(_args: argparse.Namespace) -> None:
    """Handle the 'stop' subcommand."""
    if not PID_FILE.exists():
        print("Bridge is not running (no PID file found).", file=sys.stderr)
        sys.exit(1)
    print("Bridge stopping...")
    try:
        PID_FILE.unlink()
    except FileNotFoundError:
        pass


def cmd_status(_args: argparse.Namespace) -> None:
    """Handle the 'status' subcommand."""
    try:
        pid_text = PID_FILE.read_text().strip()
        pid = int(pid_text)
    except (FileNotFoundError, ValueError):
        status = {
            "status": "stopped",
            "pid": None,
            "tmux_session": "opencode",
            "health_url": "http://localhost:8699/health",
        }
        print(json.dumps(status))
        return

    result: dict[str, str | int | None] = {
        "status": "running" if _pid_exists(pid) else "stopped",
        "pid": pid,
        "tmux_session": "opencode",
        "health_url": "http://localhost:8699/health",
    }
    print(json.dumps(result))


def cmd_send(args: argparse.Namespace) -> None:
    """Handle the 'send' subcommand."""
    print(f"Sending: {args.message}")


def cmd_queue(_args: argparse.Namespace) -> None:
    """Handle the 'queue' subcommand."""
    print("Queue: 0 messages")


def main() -> None:
    """Entry point for the hb CLI."""
    parser = argparse.ArgumentParser(
        prog="hb",
        description="hermes-opencode-bridge CLI",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"hb version {VERSION}",
    )

    subparsers = parser.add_subparsers(dest="command", help="Available commands")

    subparsers.add_parser("start", help="Start the bridge")
    subparsers.add_parser("stop", help="Stop the bridge")
    subparsers.add_parser("status", help="Show bridge status")

    send_parser = subparsers.add_parser("send", help="Send a message to the bridge")
    send_parser.add_argument("message", help="Message text to send")

    subparsers.add_parser("queue", help="Show message queue status")

    args = parser.parse_args()

    if args.command is None:
        parser.print_help()
        sys.exit(1)

    dispatch = {
        "start": cmd_start,
        "stop": cmd_stop,
        "status": cmd_status,
        "send": cmd_send,
        "queue": cmd_queue,
    }
    dispatch[args.command](args)


if __name__ == "__main__":
    main()
