"""The tmux sessions and windows of one machine: one constant program, run here or through the
machine's transport, and the reading of what it prints."""

from __future__ import annotations

import hashlib
import math
import os
import re
import subprocess
from collections.abc import Iterable
from dataclasses import dataclass, field

from actl_tmux_launcher.ui.clean import cell

# The program for one machine: constant text, everything variable is an argument.
LIST_SH = r"""
t=$1 f=$2; shift 2
command -v "$t" >/dev/null 2>&1 || exit 127
for s do
  [ "$s" = - ] && s="${TMUX_TMPDIR:-/tmp}/tmux-$(id -u)/default"
  printf '@socket %s\n' "$s"
  [ -S "$s" ] && "$t" -u -S "$s" list-panes -a -F "$f" 2>/dev/null
done
exit 0
"""
# The fields are separated by ":" and the two names come last: tmux allows no ":" in a session
# name, and older tmux prints a tab as "_".
FORMAT = (
    "#{pane_id}:#{window_index}:#{pane_index}:#{window_active}:#{pane_active}:#{session_attached}"
    ":#{session_name}:#{window_name}"
)
LINE = re.compile(r"%\d+:\d+:\d+:[01]:[01]:\d*:[^:]+:")
NAME_MAX = 80


@dataclass
class Section:
    socket: str
    sessions: list[dict] = field(default_factory=list)


def good_socket(path: object) -> bool:
    return (
        isinstance(path, str)
        and path.startswith("/")
        and len(path) <= 200
        and not any(ord(c) < 32 or ord(c) == 127 for c in path)
    )


def sockets_for(conf, *, paths, config, records: Iterable) -> list[str]:
    """The tmux servers to ask on a machine: "-" is the default one."""
    wanted = [conf.tmux_socket]
    wanted += [r.tmux.socket for r in records if r.host == conf.name and r.tmux]
    if conf.local:
        from agentctl_core.tmux.server import default_server

        wanted.append(str(default_server(paths, config).socket))
        wanted += list(config.get("discover.extra_sockets", []))
    return ["-", *dict.fromkeys(p for p in wanted if good_socket(p))]


def _session(socket: str, raw: str, attached: str) -> dict:
    name = cell(raw, NAME_MAX)
    found = {"name": name, "socket": socket, "attached": attached not in ("", "0"), "windows": []}
    if name != raw:  # cleaning changed it: tmux is then addressed by pane id
        found["key"] = hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:12]
    return found


def parse(out: str) -> list[Section]:
    sections: list[Section] = []
    seen: set[str] = set()
    sessions: dict[str, dict] = {}
    windows: dict[tuple[str, int], dict] = {}
    current: Section | None = None
    for text in out.split("\n"):
        if text.startswith("@socket "):
            path = text[len("@socket ") :]
            current = None
            if good_socket(path) and path not in seen:
                seen.add(path)
                current = Section(path)
                sections.append(current)
                sessions, windows = {}, {}
            continue
        if current is None or not LINE.match(text):
            continue
        pane, index, _, window_active, pane_active, attached, name, window_name = text.split(":", 7)
        if name not in sessions:
            sessions[name] = _session(current.socket, name, attached)
            current.sessions.append(sessions[name])
        key = (name, int(index))
        if key not in windows:
            windows[key] = {
                "index": int(index),
                "name": cell(window_name, NAME_MAX),
                "active": window_active == "1",
                "pane": pane,
            }
            sessions[name]["windows"].append(windows[key])
        elif pane_active == "1":
            windows[key]["pane"] = pane
    return sections


def reason(code: int, err: str) -> str:
    """Why a machine gave nothing: the transport's first line that says something."""
    lines = [s for s in (cell(t, 200).strip() for t in err.splitlines()) if s]
    said = next((s for s in lines if not s.startswith("**")), "")
    if said:
        return cell(said, 80)
    return "does not answer" if code == 255 else f"the listing failed with code {code}"


def command(tmux_bin: str, sockets: list[str]) -> list[str]:
    return ["sh", "-c", LIST_SH, "sh", tmux_bin, FORMAT, *sockets]


def run_on(conf, argv: list[str], limit: float = 0) -> tuple[int, str, str]:
    """Run `argv` on a machine: here without TMUX, elsewhere through its transport. `limit`:
    seconds for a program that takes longer than a listing."""
    if conf.local:
        env = {k: v for k, v in os.environ.items() if k not in ("TMUX", "TMUX_PANE")}
        try:
            done = subprocess.run(
                argv, env=env, capture_output=True, timeout=limit or 5, check=False
            )
        except subprocess.TimeoutExpired:
            return 255, "", "tmux did not answer"
        code, out, err = done.returncode, done.stdout, done.stderr
    else:
        from agentctl_core.hosts import transport

        limit = limit or min(conf.timeout or math.inf, 10)
        code, out, err = transport.get(conf).run(conf, argv, timeout=limit)
    return code, out.decode("utf-8", "replace"), err.decode("utf-8", "replace")


def read_host(conf, sockets: list[str], *, tmux_bin: str) -> dict:
    """What one machine answers; never raises. A machine that is off, broken or without tmux
    in the inventory is not called."""
    found = {"tmux": conf.tmux, "status": "ok", "error": "", "sessions": [], "sockets": []}
    if conf.mode == "off":
        return {**found, "status": "off"}
    if conf.error:
        return {**found, "status": "down", "error": cell(conf.error, 80)}
    if not conf.tmux:
        return found
    try:
        code, out, err = run_on(conf, command(tmux_bin, sockets))
    except Exception as error:  # a transport of a plugin may fail in any way
        return {**found, "status": "down", "error": cell(error, 80)}
    if code == 127:
        return {**found, "status": "no_tmux"}
    if code != 0:
        return {**found, "status": "down", "error": reason(code, err)}
    real: set[str] = set()
    for section in parse(out):
        key = os.path.realpath(section.socket) if conf.local else section.socket
        if key in real:
            continue
        real.add(key)
        if section.sessions:  # a server that runs: the first one is "the usual one"
            found["sockets"].append(section.socket)
        found["sessions"] += section.sessions
    return found
