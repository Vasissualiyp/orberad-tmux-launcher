"""The preview of the row under the cursor: what is known is printed at once, then a screen or
the rest comes from tmux or from `orberad tmux-launcher _preview`."""

from __future__ import annotations

import os
import subprocess
import sys

from orberad_tmux_launcher.ui.agents import group_preview
from orberad_tmux_launcher.ui.base import (
    BADGES,
    BOLD,
    DIM,
    RED,
    RESET,
    STATE_STYLES,
    age,
)
from orberad_tmux_launcher.ui.clean import screen
from orberad_tmux_launcher.ui.rundir import Run, cached_state
from orberad_tmux_launcher.ui.tree import adopt_proxied_sessions

NEW_AGENT_TEXT = """New agent
=========

Enter: choose the machine, the kind of agent, a recent session to resume (or a new one and
its directory) and the tmux session to add it to (or a new one).

N on any row: the same. alt-n: the same, on that row's machine.
"""
RULE = f"{DIM}{'─' * 40}{RESET}"


def agent_head(agent: dict) -> str:
    """State, place, since when, attention and the numbered answers."""
    word = agent["word"]
    loc = agent.get("loc")
    where = f"{loc['session']}:{loc['window']}  {loc['pane']}" if loc else "no tmux"
    since = age(agent.get("since_at"))
    lines = [
        f"{STATE_STYLES.get(word, '')}{BADGES.get(word, ' ')}{RESET} {agent['kind']} · {word}"
        + (f" · {since} ago" if since else ""),
        f"{agent['host']}  {where}  {agent['cwd']}".rstrip(),
    ]
    if agent["title"]:
        lines.append(f"{BOLD}{agent['title']}{RESET}")
    if agent["attention"]:
        lines.append(f"{RED}{agent['attention']}{RESET}")
    lines += [f"  {o['n']}  {o['label']}" for o in agent["options"]]
    return "\n".join([*lines, RULE])


def _emit(text: str) -> None:
    sys.stdout.write(text.rstrip("\n") + "\n")
    sys.stdout.flush()


def _rest(run: Run, ident: str) -> None:
    """Hand over to the command that has core; fzf kills it when the cursor moves on."""
    argv = [*run.read("run.json")["orberad"], "tmux-launcher", "_preview", ident]
    os.execvp(argv[0], argv)


def capture(run: Run, socket: str, pane: str) -> str | None:
    """The screen of a pane on this machine's server, cleaned; None when it cannot be read."""
    tmux = run.read("run.json").get("tmux_bin", "tmux")
    try:
        done = subprocess.run(
            [tmux, "-u", "-S", socket, "capture-pane", "-ep", "-t", pane],
            capture_output=True,
            timeout=5,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if done.returncode != 0:
        return None
    return screen(done.stdout.decode("utf-8", "replace").rstrip("\n"))


def _is_local(state: dict, host: str) -> bool:
    return any(h["host"] == host and h.get("local") for h in state["hosts"])


def _window(run: Run, ident: str, row: dict, state: dict) -> None:
    if _is_local(state, row["host"]):
        shown = capture(run, row["socket"], row["pane"])
        _emit(shown if shown is not None else "That window is not there any more.")
    else:
        _rest(run, ident)


def _agent(run: Run, ident: str, row: dict, state: dict) -> None:
    _emit(agent_head(row))
    _rest(run, ident)


def preview(run: Run, ident: str) -> None:
    row = run.row(ident) if ident else None
    state = cached_state(run)
    if row is None:
        return
    kind = row["type"]
    if kind == "agent":
        _agent(run, ident, row, state)
    elif kind in ("window", "session"):
        _window(run, ident, row, state)
    elif kind == "group":
        _emit(group_preview(state, row["id"]))
    elif kind == "new-agent":
        _emit(NEW_AGENT_TEXT)
    elif kind == "idle":
        names = "\n  ".join(row["hosts"])
        _emit(f"No tmux sessions on:\n\n  {names}\n\nEnter: choose one to start a new session on.")
    else:
        host = next(h for h in adopt_proxied_sessions(state["hosts"]) if h["host"] == row["host"])
        if host.get("status") == "down":
            _emit(f"{row['host']}\n\n{RED}{host.get('error', '')}{RESET}")
        else:
            _rest(run, ident)
