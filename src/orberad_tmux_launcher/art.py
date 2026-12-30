"""The drawing of a machine: one plain default, or the person's own from a TOML file."""

from __future__ import annotations

import tomllib
from collections.abc import Mapping
from pathlib import Path

from orberad_tmux_launcher.ui.base import RESET, host_style
from orberad_tmux_launcher.ui.clean import cell, fit, plain, screen, width

FILE_NAME = "tmux-launcher-art.toml"
MAX_BYTES = 256 * 1024
MAX_LINES, MAX_CELLS = 30, 80


def path_of(paths, own: str) -> Path:
    """Where one's own drawings belong."""
    return Path(own).expanduser() if own else paths.config_file.parent / FILE_NAME


def default(host: str, colour: int) -> str:
    name = cell(host, 34)
    inner = max(12, width(name) + 2)
    stand = inner // 2
    lines = [
        f"┌{'─' * inner}┐",
        f"│ {fit(name, inner - 2)} │",
        f"└{'─' * (stand - 1)}┬{'─' * (inner - stand)}┘",
        f"{' ' * (stand - 3)}───┴───",
    ]
    return "\n".join(f"{host_style(colour)}{line}{RESET}" for line in lines)


def _text(text: str) -> str:
    """Cleaned, at most 30 lines of 80 cells; a longer line loses its colours and is cut."""
    out = []
    for raw in screen(text.strip("\n")).removesuffix(RESET).split("\n")[:MAX_LINES]:
        line = raw.expandtabs()
        if width(plain(line)) > MAX_CELLS:
            line = fit(plain(line), MAX_CELLS)
        out.append(line + (RESET if "\x1b" in line else ""))
    return "\n".join(out)


def load(path: Path) -> tuple[Mapping[str, Mapping], str]:
    """(drawings by machine name, what is wrong with the file or "")."""
    try:
        with open(path, "rb") as handle:
            raw = handle.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return {}, ""
    except OSError as error:
        return {}, f"the art file cannot be read: {error.strerror}"
    if len(raw) > MAX_BYTES:
        return {}, "the art file is over 256 KB"
    try:
        data = tomllib.loads(raw.decode("utf-8"))
    except (ValueError, RecursionError):
        return {}, "the art file is not TOML"
    return {name: table for name, table in data.items() if isinstance(table, dict)}, ""


def drawing(drawings: Mapping[str, Mapping], host: str, colour: int) -> str:
    own = drawings.get(host, {})
    chosen = own.get("colour")
    if type(chosen) is int and 0 <= chosen <= 255:
        colour = chosen
    text = own.get("text")
    if not isinstance(text, str) or not text.strip():
        return default(host, colour)
    return "\n".join(f"{host_style(colour)}{line}{RESET}" for line in _text(text).split("\n"))
