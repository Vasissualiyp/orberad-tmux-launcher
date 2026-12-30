"""`orberad tmux-launcher _preview TOKEN`: the parts of the preview that need core."""

from __future__ import annotations

import os
import sys

from orberad_tmux_launcher import art, listing, openers, places, settings
from orberad_tmux_launcher.ui import base, rundir
from orberad_tmux_launcher.ui.clean import cell, screen
from orberad_tmux_launcher.ui.look import RULE


def transcript_text(turns) -> str:
    """The conversation, the newest last: fzf follows the end."""
    out = []
    for turn in turns:
        out.append(f"{base.BOLD}{cell(turn.role, 20)}{base.RESET}")
        if turn.text:
            out.append(screen(turn.text))
        out += [f"{base.DIM}  · {cell(tool.summary, 200)}{base.RESET}" for tool in turn.tools]
    return "\n".join(out)


def agent_text(ref: str, turns: int, lines: int) -> str:
    """The conversation of an agent, else its screen; else why there is neither."""
    from orberad.agents import rails
    from orberad.hosts import route
    from orberad.kernel.errors import OrberadError

    actor = rails.cli_actor()
    try:
        page = route.transcript(ref, actor=actor, limit=turns)
        if page.turns:
            return transcript_text(page.turns)
    except OrberadError:
        pass
    try:
        return screen(route.peek(ref, actor=actor, lines=lines, ansi=True).text)
    except OrberadError as error:
        return cell(f"nothing to show: {error}", 300)


def remote_screen(row: dict) -> str:
    target = openers.Target(row["host"], False, row["socket"], row["session"], pane=row["pane"])
    code, out = places.run_tmux(target, ["capture-pane", "-ep", "-t", row["pane"]])
    if code != 0:
        return f"{row['host']} did not show that window."
    return screen(out.rstrip("\n"))


def machine_art(data: dict) -> str:
    """The drawing of a machine and what runs on it."""
    name = data["host"]
    kept = settings.registered()
    drawings, _ = art.load(art.path_of(kept.paths, kept.settings().art_file))
    text = art.drawing(drawings, name, data.get("colour", 7))
    sessions = data.get("sessions", [])
    windows = sum(len(s.get("windows", [])) for s in sessions)
    if data.get("status") == "no_tmux":
        note = f"tmux is not installed on {name}"
    elif not data.get("tmux", True):
        number = base.session_prefix(data.get("number", ""), name)
        note = (
            f"{name} has no tmux. Its sessions are kept on this machine,\n"
            f"named {number}-..., each running a shell there.\n\nEnter: start a new one."
        )
    else:
        note = f"{len(sessions)} sessions, {windows} windows"
    return f"{text}\n\n{note}"


def show(run: rundir.Run, ident: str) -> str:
    row = run.row(ident)
    if row is None:
        return "That row is not there any more."
    kind = row["type"]
    if kind == "agent":
        turns = settings.registered().settings().preview_turns
        lines = os.environ.get("FZF_PREVIEW_LINES", "")
        text = agent_text(row["ref"], turns, int(lines) if lines.isdigit() else 40)
        return f"{text}\n{RULE}"
    if kind in ("window", "session"):
        return remote_screen(row)
    if kind == "host":
        data = row["data"]
        head = f"{data.get('error')}\n" if data.get("error") else ""
        return head + machine_art({**data, "host": cell(data["host"], listing.NAME_MAX)})
    return ""


def cmd_preview(ident: str) -> int:
    run = rundir.opened()
    sys.stdout.write(show(run, ident) + "\n")
    return 0
