"""Tests for bridge.extractor — TUI AnswerExtractor."""

from __future__ import annotations

from bridge.extractor import AnswerExtractor as AE


# ------------------------------------------------------------------ #
#  Test Fixtures                                                      #
# ------------------------------------------------------------------ #

# fmt: off

# Idle pane with ▣ Done at top
IDLE_WITH_DONE = """▣ Done

ctrl+p commands
tab agents
esc interrupt"""

# Idle pane with "Ask anything"
IDLE_WITH_ASK = """Ask anything

ctrl+p commands
tab agents
esc interrupt"""

# Busy pane with "Thinking:"
BUSY_WITH_THINKING = """Thinking: analyzing the request...

▣  Sisyphus · model · 9m 41s"""

# Busy pane with progress animation characters
BUSY_WITH_ANIMATION = """⬝■■■■■  processing...

▣  Build · model · 12.5s"""

# Clarification pane — question near prompt, no Done
CLARIFICATION_PANE = """┃  Which file should I modify?

ctrl+p commands
tab agents"""

# Normal done pane (NOT clarification)
NOT_CLARIFICATION = """┃  create a new module

I'll create the module now.
Here is the code...

▣ Done"""

# Simple answer extraction
ANSWER_SIMPLE = """▣  Build · model · 2.5s
┃  hello world
Hello! How can I help you?
▣  Build · model · 5.3s"""

# Multi-line answer extraction
ANSWER_MULTI = """▣  Build · model · 2.5s
┃  write a function
Here is the function:

def hello():
    print("world")

That's it.
▣  Build · model · 5.3s"""

# Message not found — empty pane
ANSWER_NOT_FOUND = """▣ Done

ctrl+p commands"""

# Artifact filtering input
ARTIFACTS_INPUT = """┃
╹
▀
Thinking: analyzing request
39.2K (4%)
ctrl+p commands
Build  MiniMax Coding Plan
tab agents
esc interrupt"""

# Artifact filtering with good content mixed in
FILTER_MIXED = [
    "┃",
    "Hello world",
    "╹",
    "Thinking: analyzing",
    "39.2K (4%)",
    "some real content",
    "ctrl+p commands",
    "▣  Build · model · 2.5s",
]

# Real pane data from tmux capture-pane -t opencode2
# Currently showing busy state with timer, tables, task list
REAL_PANE_BUSY = (
    "┃  - bg_06eae6b1: T6 (extractor)\n"
    "┃\n"
    "┃  Now I need to wait for them to complete.\n"
    "\n"
    "   Wave 1 全部 5 个任务已并行启动。等待完成通知。\n"
    "   ┌───────────────────────────────\n"
    "   │T1 脚手架  │quick ✅  │完成    │\n"
    "   │T2 类型+配置│quick 🔄  │...    │\n"
    "   │T3 消息队列 │quick 🔄  │...    │\n"
    "   │T4 结构化日志│quick 🔄  │...    │\n"
    "   │T5 tmux管理器│deep 🔄   │...    │\n"
    "   │T6 答案提取器│deep 🔄   │...    │\n"
    "   └───────────────────────────────┘\n"
    "\n"
    "   等待系统提醒通知...\n"
    "\n"
    "   ⬝■■■■■\n"
    "\n"
    "   ▣  Sisyphus - Ultraworker · DeepSeek V4 Pro · 9m 41s\n"
)

# fmt: on


# ------------------------------------------------------------------ #
#  is_idle                                                            #
# ------------------------------------------------------------------ #


def test_is_idle_with_done_marker():
    """pane with ▣ Done at top → is_idle=True."""
    assert AE.is_idle(IDLE_WITH_DONE) is True


def test_is_idle_with_ask_anything():
    """pane with 'Ask anything' → is_idle=True."""
    assert AE.is_idle(IDLE_WITH_ASK) is True


def test_is_idle_busy_pane_returns_false():
    """Busy pane (Thinking:) → is_idle=False."""
    assert AE.is_idle(BUSY_WITH_THINKING) is False


def test_is_idle_animation_returns_false():
    """Pane with animation → is_idle=False."""
    assert AE.is_idle(BUSY_WITH_ANIMATION) is False


# ------------------------------------------------------------------ #
#  is_busy                                                            #
# ------------------------------------------------------------------ #


def test_is_busy_with_thinking():
    """pane with 'Thinking:' → is_busy=True."""
    assert AE.is_busy(BUSY_WITH_THINKING) is True


def test_is_busy_with_animation():
    """pane with ⬝⬝⬝ characters → is_busy=True."""
    assert AE.is_busy(BUSY_WITH_ANIMATION) is True


# ------------------------------------------------------------------ #
#  is_clarification_needed                                            #
# ------------------------------------------------------------------ #


def test_is_clarification():
    """Pane with 'Which file should I' near prompt → is_clarification_needed=True."""
    assert AE.is_clarification_needed(CLARIFICATION_PANE) is True


def test_is_clarification_negative():
    """Normal Done pane → is_clarification_needed=False."""
    assert AE.is_clarification_needed(NOT_CLARIFICATION) is False


# ------------------------------------------------------------------ #
#  extract_answer                                                     #
# ------------------------------------------------------------------ #


def test_extract_answer_simple():
    """Constructed pane with sent msg + response + Done, verify answer extracted."""
    result = AE.extract_answer(ANSWER_SIMPLE, "hello world")
    assert result is not None
    assert "Hello! How can I help you?" in result


def test_extract_answer_multi_line():
    """Multi-line response, verify all lines extracted."""
    result = AE.extract_answer(ANSWER_MULTI, "write a function")
    assert result is not None
    assert "def hello():" in result
    assert 'print("world")' in result
    assert "That's it." in result


def test_extract_answer_not_found():
    """Sent message not in pane → returns None."""
    result = AE.extract_answer(ANSWER_NOT_FOUND, "hello world")
    assert result is None


def test_extract_answer_no_done_after_msg():
    """Message found but no Done marker after it → returns None."""
    pane = "┃  hello world\nsome response\n"
    result = AE.extract_answer(pane, "hello world")
    assert result is None


def test_extract_answer_fallback_match():
    """Prefix fallback (first 10 chars) works when exact match fails."""
    pane = "▣ Build · model · 1.0s\n┃  this is a very long message that gets truncated\nresponse\n▣ Build · model · 2.0s"
    result = AE.extract_answer(pane, "this is a very long sent message")
    assert result is not None
    assert "response" in result


# ------------------------------------------------------------------ #
#  filter_artifacts                                                   #
# ------------------------------------------------------------------ #


def test_filter_artifacts_removes_tui():
    """Input has ┃ ╹ ▀ chars, output has none."""
    result = AE.filter_artifacts(ARTIFACTS_INPUT.splitlines())
    assert "┃" not in result
    assert "╹" not in result
    assert "▀" not in result


def test_filter_artifacts_removes_thinking():
    """"Thinking:" line removed."""
    result = AE.filter_artifacts(FILTER_MIXED)
    assert not any("Thinking:" in line for line in result)


def test_filter_artifacts_removes_progress():
    """"39.2K (4%)" line removed."""
    result = AE.filter_artifacts(FILTER_MIXED)
    assert not any("K (" in line for line in result)


def test_filter_artifacts_removes_ctrl_p():
    """"ctrl+p commands" line removed."""
    result = AE.filter_artifacts(FILTER_MIXED)
    assert "ctrl+p commands" not in result


def test_filter_artifacts_preserves_content():
    """Real content lines survive filtering."""
    result = AE.filter_artifacts(FILTER_MIXED)
    assert "Hello world" in result
    assert "some real content" in result


# ------------------------------------------------------------------ #
#  real pane data                                                     #
# ------------------------------------------------------------------ #


def test_real_pane_detection():
    """Use captured real pane data, verify idle/busy detection is correct (not both)."""
    assert AE.is_busy(REAL_PANE_BUSY) is True
    assert AE.is_idle(REAL_PANE_BUSY) is False
    assert AE.detect_state(REAL_PANE_BUSY) == "busy"
