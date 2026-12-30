"""Cleaning of text that comes from a tmux server, a machine, an agent or a model, and the
measuring of it in terminal cells."""

from __future__ import annotations

import re
import unicodedata

# a whole escape sequence, the 8-bit forms included; an unfinished string ends at the line's end
SEQUENCE = re.compile(
    "(?:\x1b\\]|\x9d)[^\x07\x1b\x9c\n]*(?:\x07|\x1b\\\\|\x9c)?"  # OSC
    "|(?:\x1b[P_^X]|[\x90\x98\x9e\x9f])[^\x1b\x9c\n]*(?:\x1b\\\\|\x9c)?"  # DCS, APC, PM, SOS
    "|(?:\x1b\\[|\x9b)[0-?]*[ -/]*[@-~]?"  # CSI
    "|\x1b[ -/]*[0-~]?"  # any other
)
SGR = re.compile(r"\x1b\[[0-9;:]*m")
_BREAKS = re.compile("[\t\r\n\v\f\x85\u2028\u2029]+")
_HIDDEN = re.compile(
    "[\x00-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff]"
)
_SCREEN_HIDDEN = re.compile(
    "[\x00-\x08\x0b-\x1a\x1c-\x1f\x7f-\x9f\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\ud800-\udfff]"
)
RESET = "\x1b[0m"


def cell(text: object, limit: int = 200) -> str:
    """One line of plain text: no escape sequence, no control or direction character."""
    text = SEQUENCE.sub("", str(text or ""))
    return _HIDDEN.sub("", _BREAKS.sub(" ", text))[:limit]


def screen(text: str) -> str:
    """A screen or a conversation for the preview: lines, tabs and colours stay."""

    def keep(match: re.Match[str]) -> str:
        return match[0] if SGR.fullmatch(match[0]) else ""

    text = SEQUENCE.sub(keep, text.replace("\r\n", "\n"))
    # the escape of a kept colour must survive the removal of the other controls
    return _SCREEN_HIDDEN.sub("", text) + RESET


def plain(text: str) -> str:
    """A rendered row without its colours."""
    return SGR.sub("", text)


def width(text: str) -> int:
    """Terminal cells: wide characters take two, and VS16 widens a narrow symbol to two."""
    cells = 0
    for i, c in enumerate(text):
        if c == "️":
            cells += 1 if i and unicodedata.east_asian_width(text[i - 1]) not in "WF" else 0
        elif not unicodedata.combining(c):
            cells += 2 if unicodedata.east_asian_width(c) in "WF" else 1
    return cells


def fit(text: str, size: int) -> str:
    """text cut to size cells (with …) and padded on the right."""
    if size <= 0:
        return ""
    if width(text) <= size:
        return text + " " * (size - width(text))
    while text and width(text) > size - 1:
        text = text[:-1]
    cut = text + "…"
    return cut + " " * (size - width(cut))
