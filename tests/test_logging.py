import json
import logging
from pathlib import Path

import pytest
import structlog

from bridge.logging import configure_logging, get_logger


@pytest.fixture(autouse=True)
def _reset_logging():
    """Reset logging configuration before and after every test."""
    structlog.reset_defaults()
    root = logging.getLogger()
    root.handlers.clear()
    yield
    structlog.reset_defaults()
    root = logging.getLogger()
    root.handlers.clear()


class TestLogging:
    def test_logger_creates_json_file(self, tmp_path):
        """Configure, log 3 messages → file exists with 3 valid JSON lines."""
        log_file = tmp_path / "test.log"
        configure_logging(log_file=str(log_file))
        logger = get_logger("test_mod")

        logger.info("message_received", message_id="m-1")
        logger.info("message_queued", message_id="m-2")
        logger.info("state_change", message_id="m-3", old_state="idle", new_state="active")

        assert log_file.exists()
        lines = log_file.read_text().strip().splitlines()
        assert len(lines) == 3, f"Expected 3 lines, got {len(lines)}"
        for i, line in enumerate(lines):
            try:
                json.loads(line)
            except json.JSONDecodeError as exc:
                pytest.fail(f"Line {i + 1} is not valid JSON: {exc}")

    def test_json_has_required_keys(self, tmp_path):
        """Each JSON line must contain event, level, timestamp, module."""
        log_file = tmp_path / "test.log"
        configure_logging(log_file=str(log_file))
        logger = get_logger("test_mod")

        logger.info("message_received", message_id="abc-123")
        logger.error("error", message_id="err-1", error_type="ConnectionError")

        lines = log_file.read_text().strip().splitlines()
        for line in lines:
            record = json.loads(line)
            for key in ("event", "level", "timestamp", "module"):
                assert key in record, f"Missing required key '{key}' in {record}"

    def test_console_output(self, capsys, tmp_path):
        """INFO messages appear in console (stderr/stdout)."""
        log_file = tmp_path / "test.log"
        configure_logging(log_file=str(log_file))
        logger = get_logger("console_mod")

        logger.info("message_received", message_id="c-1")

        captured = capsys.readouterr()
        output = captured.out + captured.err
        assert "message_received" in output, f"Console output missing event name:\n{output}"

    def test_level_filtering(self, capsys, tmp_path):
        """DEBUG messages → file YES, console NO.  Content preserved at DEBUG."""
        log_file = tmp_path / "test.log"
        configure_logging(log_file=str(log_file))
        logger = get_logger("filter_mod")

        logger.debug("tmux_command", command="send-keys", content="secret123")

        captured = capsys.readouterr()
        output = captured.out + captured.err
        assert "tmux_command" not in output, (
            f"DEBUG message leaked to console:\n{output}"
        )

        file_content = log_file.read_text()
        assert "tmux_command" in file_content, "DEBUG message missing from file"
        record = json.loads(file_content.strip().splitlines()[-1])
        assert record["event"] == "tmux_command"
        assert record.get("content") == "secret123", (
            "content field not preserved at DEBUG"
        )

    def test_log_rotation(self, tmp_path):
        """Writing > max_bytes triggers rotation → backup file created."""
        log_file = tmp_path / "rotating.log"
        configure_logging(log_file=str(log_file), max_bytes=1024, backup_count=2)
        logger = get_logger("rotation_mod")

        big = "x" * 600
        for i in range(5):
            logger.debug("message_queued", message_id=f"big-{i}", payload=big)

        backup = Path(str(log_file) + ".1")
        assert backup.exists(), f"Expected backup file {backup} not found"

    def test_privacy_strips_content_at_info(self, tmp_path):
        """Privacy: INFO messages must NOT contain content fields in file."""
        log_file = tmp_path / "test.log"
        configure_logging(log_file=str(log_file))
        logger = get_logger("privacy_mod")

        logger.info("message_received", message_id="private-1", content="should be stripped",
                     body="also stripped", full_message="stripped too")
        logger.debug("message_received", message_id="private-2", content="should remain")

        lines = log_file.read_text().strip().splitlines()
        info_record = json.loads(lines[0])
        debug_record = json.loads(lines[1])

        assert info_record["event"] == "message_received"
        assert "content" not in info_record, "content leaked at INFO"
        assert "body" not in info_record, "body leaked at INFO"
        assert "full_message" not in info_record, "full_message leaked at INFO"
        assert info_record.get("message_id") == "private-1"

        assert debug_record.get("content") == "should remain", "content missing at DEBUG"
