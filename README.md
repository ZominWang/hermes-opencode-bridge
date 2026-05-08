# Hermes-OpenCode Bridge

[![CI](https://github.com/ZominWang/hermes-opencode-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/ZominWang/hermes-opencode-bridge/actions/workflows/ci.yml)

Reliable two-way message relay between WeChat and OpenCode via tmux.

The bridge runs as an independent async service. Incoming messages from WeChat (via Hermes Gateway) flow into a FIFO queue, get dispatched through a state machine, typed into an OpenCode tmux session, and answers are extracted from the TUI pane and relayed back. The return path uses the Hermes CLI for message delivery.

## Quick Start

```bash
git clone https://github.com/ZominWang/hermes-opencode-bridge.git
cd hermes-opencode-bridge
uv sync
uv run hb --help
uv run hb status
```

Environment configuration (all prefixed `BRIDGE_`):

| Variable | Default | Purpose |
|---|---|---|
| `BRIDGE_TMUX_SESSION` | `opencode` | tmux session name |
| `BRIDGE_OPENCODE_CMD` | `opencode` | OpenCode launch command |
| `BRIDGE_WEBHOOK_PORT` | `8699` | Health HTTP port |
| `BRIDGE_POLL_INTERVAL` | `2.0` | Pane poll interval (seconds) |
| `BRIDGE_MESSAGE_TIMEOUT` | `300` | Max wait for answer (seconds) |
| `BRIDGE_MAX_QUEUE_SIZE` | `100` | Max pending messages |

## Architecture

```
WeChat --> Hermes Gateway --> Bridge Service --> tmux --> OpenCode
                                  |
                           Hermes CLI (return path)
```

## Components

- **Message Queue** (`bridge/queue.py`): FIFO with backpressure. Rejects enqueue when full (`QueueFullError`).
- **Tmux Manager** (`bridge/tmux.py`): Session lifecycle, stale socket cleanup, key injection, pane capture. Guards against known tmux anti-patterns (no `bash -ic`, no custom `-L` socket, no Ctrl+C in WSL).
- **Answer Extractor** (`bridge/extractor.py`): Pure regex/string parser for OpenCode TUI output. Detects Done markers, strips TUI decoration, extracts answer text. Stateless class method API.
- **State Machine** (`bridge/state_machine.py`): Validated transitions: `IDLE -> BUSY -> IDLE`, with `WAITING_CLARIFICATION`, `ERROR`, and `RECOVERING` states. Callback-driven.
- **Request Handler** (`bridge/handler.py`): Orchestrates the full pipeline: dequeue, wait-for-idle, transition, send via tmux, poll for Done, extract, mark complete.
- **Health Server** (`bridge/health.py`): HTTP endpoints on `:8699` (`/health`, `/health/ready`, `/health/live`). Exposes bridge state, queue size, uptime.
- **Hermes Client** (`bridge/hermes_client.py`): Async subprocess wrapper around the Hermes CLI for return-path message delivery.

## CLI

```
hb start           Start bridge service
hb stop            Stop bridge service
hb status          Show bridge status (JSON)
hb send "message"  Send message to OpenCode
hb queue           Show message queue
```
