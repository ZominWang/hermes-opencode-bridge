"""TUI AnswerExtractor for parsing tmux pane content from OpenCode.

Key design constraints:
    - Done marker is at pane TOP (newest content first), NOT bottom.
    - Pure regex/string operations only — no AI/ML.
    - Patterns and filtering rules reused from ~/.hermes/scripts/opencode-relay.py.
"""

from __future__ import annotations

import re
from typing import ClassVar


class AnswerExtractor:
    """Parse OpenCode TUI tmux pane content to detect state and extract answers.

    The tmux pane layout (top = newest content):

        ▣  Build · model · 2.5s          ← Done marker at TOP
        ┃  user message                  ← sent message appears after Done
        Thinking: ...                    ← agent thinking
        actual response lines...         ← the answer
        ▣  Build · model · 1.2s          ← new Done marker for THIS response

    When a NEW response comes:
        - Old Done marker scrolls off top
        - New Done marker appears at top
        - Done count stays same or decreases (not increases)
    """

    #: Regex matching a Done marker line (from existing relay).
    DONE_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"▣.*Build.*·.*[0-9]+\.[0-9]+s"
    )

    #: Alternative Done pattern for different opencode modes.
    DONE_SIMPLE_RE: ClassVar[re.Pattern[str]] = re.compile(r"^\s*▣\s+Done\b")

    #: Lines consisting only of standalone TUI decoration characters.
    TUI_STANDALONE: ClassVar[frozenset[str]] = frozenset({"┃", "╹", "▀"})

    #: Progress animation characters indicating agent is busy.
    PROGRESS_ANIMATION: ClassVar[str] = "⬝"

    #: "Ask anything" prompt — idle when present and no thinking/anim.
    ASK_ANYTHING: ClassVar[str] = "Ask anything"

    #: "Thinking:" label — always means busy.
    THINKING_MARKER: ClassVar[str] = "Thinking:"

    #: Patterns for status-bar lines to strip during answer extraction.
    STATUS_BAR_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"Build\s+MiniMax|MiniMax\s+Coding\s+Plan"
    )
    TOKEN_COUNT_RE: ClassVar[re.Pattern[str]] = re.compile(
        r"^[0-9]+\.[0-9]+K.*[0-9]+%\)"
    )
    SHORTCUT_HINTS: ClassVar[frozenset[str]] = frozenset({
        "ctrl+p commands",
        "tab agents",
        "esc interrupt",
    })

    # ------------------------------------------------------------------ #
    #  State Detection                                                    #
    # ------------------------------------------------------------------ #

    @classmethod
    def is_idle(cls, pane_text: str) -> bool:
        """Return True if OpenCode is idle and ready for a new message.

        Idle means:
            - "Ask anything" prompt is visible, OR "▣ Done" marker at top.
            - No "Thinking:" text in pane.
            - No progress animation (⬝⬝⬝) in pane.
        """
        if cls.THINKING_MARKER in pane_text:
            return False
        if cls.PROGRESS_ANIMATION in pane_text:
            return False
        # Check for idle indicators
        if cls.ASK_ANYTHING in pane_text:
            return True
        if cls.DONE_SIMPLE_RE.search(pane_text):
            return True
        return False

    @classmethod
    def is_busy(cls, pane_text: str) -> bool:
        """Return True if OpenCode is actively working.

        Busy means:
            - "Thinking:" appears in pane, OR
            - Progress animation (⬝⬝⬝) appears, OR
            - A timer is incrementing (▣ ... · Xm Xs or · X.Xs pattern).
        """
        if cls.THINKING_MARKER in pane_text:
            return True
        if cls.PROGRESS_ANIMATION in pane_text:
            return True
        # A Done/Build marker with time indicates active processing.
        # The timer changes over time when busy.
        if cls.DONE_RE.search(pane_text):
            return True
        # Also match "· Xm Xs" timer (e.g. "· 9m 41s") which is NOT in DONE_RE
        if re.search(r"▣.*·\s*\d+m\s*\d+s", pane_text):
            return True
        return False

    @classmethod
    def is_clarification_needed(cls, pane_text: str) -> bool:
        """Return True if OpenCode is asking a clarifying question.

        Indicators:
            - Question marks (?) near the prompt area (┃ prefixed lines).
            - No Done marker present.
        """
        # If already Done, no clarification is needed (task completed).
        if cls.DONE_SIMPLE_RE.search(pane_text):
            return False
        if cls.DONE_RE.search(pane_text):
            return False
        # Look for "?" in prompt-adjacent lines (lines with ┃ prefix).
        for line in pane_text.split("\n"):
            stripped = line.strip()
            if "┃" in stripped and "?" in stripped:
                return True
        return False

    @classmethod
    def detect_state(cls, pane_text: str) -> str:
        """Return a state label for the pane content.

        Returns one of: "idle", "busy", "clarification", "error", "unknown".
        """
        if cls.is_clarification_needed(pane_text):
            return "clarification"
        if cls.is_idle(pane_text):
            return "idle"
        if cls.is_busy(pane_text):
            return "busy"
        return "unknown"

    # ------------------------------------------------------------------ #
    #  Answer Extraction                                                  #
    # ------------------------------------------------------------------ #

    @classmethod
    def get_done_positions(cls, lines: list[str]) -> list[int]:
        """Return line indices where Done markers appear.

        Checks both DONE_RE (▣.*Build.*·.*decimal-seconds) and
        DONE_SIMPLE_RE (▣ Done).
        """
        positions: list[int] = []
        for i, line in enumerate(lines):
            if cls.DONE_RE.search(line) or cls.DONE_SIMPLE_RE.search(line):
                positions.append(i)
        return positions

    @classmethod
    def _find_message_line(cls, lines: list[str], sent_message: str) -> int | None:
        """Locate the sent message line in the pane.

        Strategy (same as existing relay):
            1. Exact match of sent_message in a line containing ┃.
            2. Fallback: partial match of first 10 chars with ┃.
        """
        for i, line in enumerate(lines):
            if sent_message in line and "┃" in line:
                return i

        short = sent_message[:10]
        for i, line in enumerate(lines):
            if short in line and "┃" in line:
                return i

        return None

    @classmethod
    def extract_answer(
        cls, pane_text: str, sent_message: str
    ) -> str | None:
        """Extract the answer that follows *sent_message* in the pane.

        Algorithm:
            1. Find the line containing *sent_message* (exact or 10-char
               prefix match with ┃ prefix).
            2. Find the next Done marker AFTER that line.
            3. Collect all non-empty, filtered lines between message+1
               and Done.
            4. Return the joined lines, or None if not found.

        Returns:
            The extracted answer text, or None if the message was not found
            or no Done marker appears after it.
        """
        lines = pane_text.split("\n")

        msg_idx = cls._find_message_line(lines, sent_message)
        if msg_idx is None:
            return None

        done_positions = cls.get_done_positions(lines)
        next_done: int | None = None
        for dp in done_positions:
            if dp > msg_idx:
                next_done = dp
                break

        if next_done is None:
            return None

        answer_lines: list[str] = []
        for i in range(msg_idx + 1, next_done):
            stripped = lines[i].strip()
            if not stripped:
                continue
            answer_lines.append(stripped)

        filtered = cls.filter_artifacts(answer_lines)
        return "\n".join(filtered) if filtered else None

    # ------------------------------------------------------------------ #
    #  Artifact Filtering                                                 #
    # ------------------------------------------------------------------ #

    @classmethod
    def filter_artifacts(cls, lines: list[str]) -> list[str]:
        """Remove TUI rendering artifacts from a list of lines.

        Filters applied (from existing relay + docs):
            - Standalone TUI chars: lines that are only "┃", "╹", "▀"
            - "Thinking:" lines
            - Status bar lines containing "Build MiniMax" / "MiniMax Coding Plan"
            - Token count lines matching ``^[0-9]+\\.[0-9]+K.*[0-9]+%``
            - Shortcut hint lines: "ctrl+p commands", "tab agents", "esc interrupt"
            - Done marker lines (both DONE_RE and DONE_SIMPLE_RE patterns)

        Note:
            Does NOT strip lines that happen to contain these characters
            as part of actual content. Only whole-line matches are removed.
        """
        result: list[str] = []
        for line in lines:
            if cls._is_artifact(line):
                continue
            result.append(line)
        return result

    @classmethod
    def _is_artifact(cls, line: str) -> bool:
        """Return True if *line* is a known TUI artifact to be filtered out."""
        # Standalone decoration characters
        if line in cls.TUI_STANDALONE:
            return True
        # Thinking label
        if cls.THINKING_MARKER in line:
            return True
        # Status bar
        if cls.STATUS_BAR_RE.search(line):
            return True
        # Token count (e.g. "39.2K (4%)")
        if cls.TOKEN_COUNT_RE.match(line):
            return True
        # Shortcut hints
        if line in cls.SHORTCUT_HINTS:
            return True
        # Done markers (should not appear in extracted answer)
        if cls.DONE_RE.search(line) or cls.DONE_SIMPLE_RE.search(line):
            return True
        return False
