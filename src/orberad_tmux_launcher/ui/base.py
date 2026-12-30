"""Colours, state glyphs and the small pieces every row is made of."""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass

from orberad_tmux_launcher.ui.clean import SGR, cell

BOLD_BLUE, YELLOW, DIM, RED, GREEN, RESET = (
    "\033[1;34m",
    "\033[33m",
    "\033[2m",
    "\033[31m",
    "\033[32m",
    "\033[0m",
)
BOLD, ITALIC = "\033[1m", "\033[3m"
HL_ON, HL_OFF = "\033[1;4m", "\033[22;24m"

# the glyphs that `orberad symbols` prints, one for each word of a card
BADGES = {
    "working": "▶",
    "waiting_input": "?",
    "needs_permission": "!",
    "done": "✓",
    "idle": "○",
    "error": "✗",
    "limited": "‖",
    "dead": "†",
    "background": "◐",
}
BLOCKED = frozenset({"needs_permission", "waiting_input", "error"})
NEEDS_YOU = BLOCKED | {"done"}
# the worst first: a window shows the worst state of its agents
STATE_RANK = {
    word: rank
    for rank, word in enumerate(
        (
            *("needs_permission", "waiting_input", "error", "working", "background", "limited"),
            *("done", "idle", "dead"),
        )
    )
}
ROLL_UP = ("needs_permission", "waiting_input", "error", "limited", "done", "working", "background")
STATE_STYLES = {
    "needs_permission": "\033[1;31m",
    "waiting_input": "\033[1;31m",
    "error": "\033[1;31m",
    "limited": "\033[35m",
    "done": "\033[32m",
    "working": "\033[33m",
    "background": "\033[33m",
    "idle": DIM,
    "dead": DIM,
}
DETAIL_STYLES = {
    **STATE_STYLES,
    "working": "\033[3;33m",
    "background": "\033[2;33m",
    "idle": "\033[2;3m",
}
PALETTE = (39, 213, 214, 141, 48, 226, 203, 114, 79, 208, 105, 156)
NEW_AGENT_STYLE = "\033[1;38;5;208m"  # bold orange: nothing else in the picker uses it

PREVIEW_PERCENT = 50
# The preview goes under the list instead of beside it when the window is
# portrait-shaped (cells are about twice as tall as wide, so columns <
# STACK_ASPECT * lines) or too narrow for two panes. Judging by shape, not by a
# column count, keeps a landscape monitor with a small logical width side by
# side. fzf re-checks by itself (see --preview-window): it goes under the list too
# when the preview would get fewer than NARROW_COLUMNS columns.
NARROW_COLUMNS = 80
STACK_ASPECT = 2


@dataclass(frozen=True)
class Row:
    """One line of the list. `number` is None on a line that takes none."""

    token: str
    text: str  # what is shown, with colours
    number: int | None = None
    host: str = ""  # the agents page: the machine of the row


def token(letter: str, *identity: object) -> str:
    """The hidden id of a row: the same for the same thing in every reading."""
    joined = "\0".join(str(part) for part in identity)
    digest = hashlib.sha256(joined.encode("utf-8", "replace")).hexdigest()
    return f"{letter}-{digest[:12]}"


def stacked(cols: int, lines: int) -> bool:
    return cols < NARROW_COLUMNS or cols < STACK_ASPECT * lines


def worst(states):
    return min(states, key=lambda s: STATE_RANK.get(s, 99), default=None)


def agent_counts(states) -> str:
    """Roll-up for session and machine lines: "?1 ✓2 ▶1"."""
    return " ".join(
        f"{STATE_STYLES[s]}{BADGES[s]}{n}{RESET}"
        for s in ROLL_UP
        if (n := sum(1 for x in states if x == s))
    )


def highlight(text: str, terms) -> str:
    """Underline the parts of text matching any search term."""
    if not terms:
        return text
    pattern = "|".join(re.escape(t) for t in sorted(terms, key=len, reverse=True))
    return re.sub(f"({pattern})", f"{HL_ON}\\1{HL_OFF}", text, flags=re.IGNORECASE)


def line(row: Row) -> str:
    """The line fzf gets: the token, which it hides, a tab and what is shown."""
    num = f"{row.number:>3}" if row.number else "   "
    # a text with a line break would split the row in two: fzf lists one line per row
    display = re.sub(r"[\t\r\n\v\f\u2028\u2029\x85]+", " ", row.text)
    # only colours are escapes here; whatever else got this far is dropped
    parts = re.split(f"({SGR.pattern})", display)
    display = "".join(p if i % 2 else cell(p, 1000) for i, p in enumerate(parts))
    return f"{row.token}\t{DIM}{num}{RESET} {display}"


def age(ts: float | None) -> str:
    if not ts:
        return ""
    secs = max(0, int(time.time()) - int(ts))
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= n:
            return f"{secs // n}{unit}"
    return f"{secs}s"


def host_style(colour: int) -> str:
    return f"\033[38;5;{int(colour) % 256}m"


def list_width() -> int:
    """Columns of the list: fzf's width minus the side preview (when it is
    beside the list) and the gutter."""
    cols = int(os.environ.get("FZF_COLUMNS") or 0)
    if not cols:
        return 70
    preview = os.environ.get("ORBERAD_TMUX_LAUNCHER_PREVIEW", "auto")
    beside = cols * PREVIEW_PERCENT // 100
    under = stacked(cols, int(os.environ.get("FZF_LINES") or 24)) or beside < NARROW_COLUMNS
    if preview in ("down", "off") or (preview == "auto" and under):
        return cols - 4
    return cols - beside - 4


def section_header(label: str, status: str = "", colour: str = BOLD_BLUE) -> Row:
    """A full-width rule naming a group of machines, so groups stand apart even
    without colour."""
    width = list_width()
    title = f"━━ {label}  {status}" if status else f"━━ {label}"
    fill = max(3, width - 4 - len(SGR.sub("", title)) - 1)
    return Row(
        "",
        f"{colour}━━ {label}{RESET}"
        + (f"  {status}" if status else "")
        + f" {colour}{'━' * fill}{RESET}",
    )


def session_prefix(number: str, name: str) -> str:
    """The word new tmux sessions of a machine start with: its number, else its name."""
    return re.sub(r"[^A-Za-z0-9_-]", "_", number or name)
