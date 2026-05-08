# Architecture

## Design Decisions

### Why an independent service

The bridge is not a Hermes plugin. It manages its own tmux session lifecycle, state machine, message queue, and health server. Coupling these to Hermes' process would entangle failure domains: a tmux crash could take down the gateway. Running as a standalone service gives it independent deploy, monitoring, and restart semantics.

### Why asyncio

The workload is entirely IO-bound: tmux subprocess calls, HTTP health checks, queue blocking, and pane polling. asyncio handles concurrent IO in a single thread with lower overhead than threading and without the complexity of multiprocessing. No CPU-heavy work exists to justify workers.

### Why Hermes CLI for the return path

Answers are delivered back to WeChat by shelling out to the Hermes CLI (`hermes_cli/main.py message send`). The alternative -- an HTTP webhook -- is simpler in principle but requires webhook endpoint support in Hermes that is not yet confirmed. The CLI subprocess approach uses an already-proven interface and avoids coupling to unvalidated Hermes internals.

## Component Diagram

```
                          +------------------+
                          |   Health Server  |
                          |   :8699          |
                          +--------+---------+
                                   | monitors
+---------+     +----------+  +----v-----+  +-----------+  +----------+
| WeChat  | --> |  Hermes  |  |  Bridge  |  |   tmux    |  | OpenCode |
|         |     | Gateway  |  |  Service |  |  Session  |  |   TUI    |
+---------+     +-----+----+  +--+---+---+  +-----+-----+  +----------+
                      |          |   |            |
                      |    +-----+   +--------+   |
                      |    |                  |   |
                      | +--v----+       +-----v-+ |
                      | | Queue | <---  | State | |
                      | | (FIFO)|       |Machine| |
                      | +---+---+       +---+---+ |
                      |     |               |     |
                      |  +--v----+     +----v--+  |
                      |  |Handler| --> |Extract|  |
                      |  +-------+     +---+---+  |
                      |                    |      |
                      |   +----------------+      |
                      +---| Hermes CLI            |
                          | (return path)         |
                          +-----------------------+
```

## Data Flow (message lifecycle)

```
1. Hermes Gateway receives WeChat message
2. Bridge receives message, enqueues as Message(QUEUED)
3. Handler dequeues, sets status SENDING
4. Handler waits for state machine IDLE
5. State machine: IDLE --> BUSY
6. Handler sends text via tmux send-keys to OpenCode pane
7. Handler polls capture-pane in a loop, checking for Done marker
8. Extractor strips TUI decoration, extracts answer text
9. Message status: DONE (or FAILED on timeout)
10. State machine: BUSY --> IDLE
11. HermesClient shells out to Hermes CLI to send answer back to WeChat
```

## State Machine

```
                         +-------+
                         | IDLE  |<------------------+
                         +---+---+                   |
                             |                       |
                      msg arrives               recovery ok
                             |                       |
                             v                       |
                         +---+---+              +----+-----+
                         | BUSY  |--- timeout -->|  ERROR   |
                         +---+---+              +----+-----+
                             |                       |
                 clarification                recovery fails
                 needed                              |
                             |                       v
                  +----------v----+           +-----------+
                  | WAITING_       |           |RECOVERING |
                  | CLARIFICATION  |--- done-->|           |
                  +---------------+           +-----------+
```

Valid transitions:
- `IDLE` -> `BUSY`, `ERROR`
- `BUSY` -> `IDLE`, `WAITING_CLARIFICATION`, `ERROR`
- `WAITING_CLARIFICATION` -> `BUSY`, `IDLE`
- `ERROR` -> `RECOVERING`
- `RECOVERING` -> `IDLE`, `ERROR`

Invalid transitions raise `InvalidStateTransition`. State is unchanged on failure.

## Error Handling Strategy

**Auto-recovery (transparent).** The TmuxManager cleans stale `/tmp/tmux-*` sockets before creating a new session. If the tmux server died, the next `create_session` call removes orphaned socket files and starts fresh.

**Retry with timeout.** The RequestHandler polls the tmux pane for a Done marker on `poll_interval` (default 2s). If no answer appears within `message_timeout` (default 300s), the message is marked `FAILED` and a `MessageTimeoutError` is raised.

**Escalation.** When `message_timeout` expires, the state machine transitions to `ERROR`. From `ERROR`, the bridge enters `RECOVERING` and attempts to restore the tmux session. Success returns to `IDLE`. Failure loops back to `ERROR`, triggering operator-visible logs and health endpoint status changes.

**Health visibility.** The `/health` endpoint exposes `bridge_state` and `queue_size`. Monitoring tools can alert on sustained `ERROR` state or queue buildup.

**Privacy-aware logging.** Message content is stripped at INFO level and above (only IDs preserved). Full content appears only at DEBUG level, in the rotating JSON log file at `/tmp/bridge.log`.
