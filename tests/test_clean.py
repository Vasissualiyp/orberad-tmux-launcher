from __future__ import annotations

import pytest

import data
from orberad_tmux_launcher.ui import base, clean


@pytest.mark.parametrize("text", data.HOSTILE)
def test_a_cell_is_one_line_of_plain_text(text):
    cell = clean.cell(f"a{text}b")
    assert not any(ord(c) < 32 or 0x7F <= ord(c) < 0xA0 for c in cell)
    assert "\u202e" not in cell


@pytest.mark.parametrize("text", data.HOSTILE)
def test_a_line_keeps_colours_only_and_one_tab(text):
    row = base.Row("w-000000000000", f"{base.DIM}x{base.RESET}{text}", 1)
    shown = base.line(row)
    assert shown.count("\t") == 1
    assert "\n" not in shown
    assert "\x1b" not in clean.SGR.sub("", shown)


def test_a_screen_keeps_colours_and_drops_everything_else():
    text = "\x1b[31mred\x1b[0m\tx\r\n\x1b]52;c;aGk=\x07\x1b[2J\x1b]8;;http://example.com\x1b\\k"
    shown = clean.screen(text + "\x1bP1$r\x1b\\\x9b5Aend\x07")
    assert shown == "\x1b[31mred\x1b[0m\tx\nkend\x1b[0m"


def test_fit_counts_cells():
    assert clean.fit("種まき", 4) == "種… "
    assert clean.width(clean.fit("種まき", 4)) == 4
    assert clean.fit("logs", 6) == "logs  "
