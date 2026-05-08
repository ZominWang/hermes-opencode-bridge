# Contributing

## Setup

```bash
git clone https://github.com/ZominWang/hermes-opencode-bridge.git
cd hermes-opencode-bridge
uv sync --dev
```

Python 3.12+ required. `uv sync --dev` installs the runtime dependencies (aiohttp, pydantic, pydantic-settings, structlog) plus dev tooling (pytest, pytest-asyncio, pytest-cov, ruff, mypy).

## TDD Workflow

All changes follow a three-phase cycle:

**RED -- write a failing test.** Add a test that asserts the new behaviour you want. Run it to confirm it fails. Tests live in `tests/` with one module per source file (`tests/test_queue.py` tests `bridge/queue.py`).

**GREEN -- minimal implementation.** Write just enough code to make the test pass. No refactoring, no polish at this stage.

**REFACTOR -- clean up without changing behaviour.** Once tests are green, improve naming, extract helpers, deduplicate. The test suite keeps you safe.

## Running Tests

```bash
# Full suite
uv run pytest tests/ -v

# Single file
uv run pytest tests/test_queue.py -v

# With coverage
uv run pytest tests/ -v --cov=bridge --cov-report=term-missing

# Exclude integration tests (tmux)
uv run pytest tests/ -v --ignore=tests/test_tmux.py
```

Async tests use `pytest-asyncio` with `asyncio_mode = "auto"` (no decorators needed). Test fixtures follow the arrange/act/assert pattern and mock external dependencies (tmux, Hermes CLI) using `unittest.mock`.

## Linting and Type Checking

```bash
# Ruff (lint + formatting)
uv run ruff check bridge/

# Mypy (static type checking)
uv run mypy bridge/ --ignore-missing-imports
```

Ruff is configured for Python 3.12 with 100-char line length. Mypy uses `--ignore-missing-imports` to tolerate untyped third-party packages.

## PR Process

1. Create a branch from `main`: `git checkout -b feat/my-change`
2. Write tests first (RED), then implementation (GREEN), then clean up (REFACTOR)
3. Run the full CI check locally:
   ```bash
   uv run ruff check bridge/ && uv run mypy bridge/ --ignore-missing-imports && uv run pytest tests/ -v --ignore=tests/test_tmux.py
   ```
4. Commit with a descriptive message
5. Push and open a PR against `main`
6. CI runs lint, type check, and tests on push
7. Request review. Merge after approval and green CI

## Project Structure

```
bridge/
  __init__.py        Package exports (Message, BridgeState, config_from_env, etc.)
  cli.py             CLI entry point (hb start/stop/status/send/queue)
  config.py          Pydantic settings (env vars prefixed BRIDGE_)
  extractor.py       TUI pane parser (stateless, regex-based)
  handler.py         Message pipeline orchestrator
  health.py          aiohttp health-check server (:8699)
  hermes_client.py   Async Hermes CLI subprocess wrapper
  logging.py         Structlog config (JSON file + coloured console, privacy filtering)
  queue.py           asyncio FIFO queue with backpressure
  state_machine.py   Validated state transitions (IDLE/BUSY/ERROR/RECOVERING)
  tmux.py            Tmux session lifecycle and pane operations
  types.py           Data types (Message, MessageStatus, BridgeState)
tests/
  test_*.py          One test module per source file
```
