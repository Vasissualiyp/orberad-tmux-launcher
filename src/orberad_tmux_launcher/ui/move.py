"""alt-v: move the cursor row, the selection or a whole group to a project group."""

from __future__ import annotations

import subprocess

from orberad_tmux_launcher.ui.act import orberad, pause
from orberad_tmux_launcher.ui.agents import agent_sections, visible_agents
from orberad_tmux_launcher.ui.base import RESET
from orberad_tmux_launcher.ui.rundir import Run, cached_state

NEW, AUTO = "@new", "@auto"


def move_targets(run: Run, idents: list[str]) -> list[dict]:
    """The agents to move: each selected agent row, and for a group header line every agent of
    that group."""
    found: dict[str, dict] = {}
    for ident in idents:
        row = run.row(ident)
        if not row:
            continue
        if row["type"] == "agent":
            found[row["ref"]] = row
        elif row["type"] == "group":
            state = cached_state(run)
            sections = agent_sections(visible_agents(state, []), state["fleet"]["groups"])
            for section in sections:
                if section["id"] == row["id"]:
                    found.update({a["ref"]: a for a in section["agents"]})
    return list(found.values())


def group_choices(run: Run) -> list[tuple[str, str]]:
    """[(label, value)]: the groups by name, then a new group and automatic."""
    groups = sorted(run.fleet()["groups"], key=lambda g: g["name"].lower())
    return [
        *((f"\033[38;5;{g['colour'] % 256}m▌{RESET}{g['name']}", g["id"]) for g in groups),
        ("＋ new group…", NEW),
        ("↺ automatic", AUTO),
    ]


def move_to_group(run: Run, agents: list, value: str, name: str = "", remember: bool = False):
    """Run `orberad group`; returns the text to show."""
    refs = [a["ref"] for a in agents]
    if value == NEW:
        if name.startswith("-"):
            return "a group name must not start with -"
        worked, said = orberad(run, "group", "new", name)
        if not worked:
            return f"group move failed: {said}"
        value = name
    if value == AUTO:
        words = ["group", "set", "--auto", *refs]
    else:
        words = ["group", "set", value, *(["--remember"] if remember else []), *refs]
    worked, said = orberad(run, *words)
    return f"moved {len(refs)}" if worked else f"group move failed: {said}"


def _choose(run: Run, count: int) -> tuple[str, bool]:
    header = (
        f"move {count} agent{'s' if count != 1 else ''} · enter: move · "
        "ctrl-r: move and remember as a rule · esc: cancel"
    )
    choices = group_choices(run)
    done = subprocess.run(
        [
            "fzf",
            "--ansi",
            "--layout=reverse",
            "--delimiter=\t",
            "--with-nth=2..",
            "--expect=ctrl-r",
            "--prompt=move to group> ",
            f"--header={header}",
        ],
        input="\n".join(f"{value}\t{label}" for label, value in choices).encode(),
        stdout=subprocess.PIPE,
        check=False,
    )
    out = done.stdout.decode("utf-8", "replace")
    if done.returncode != 0 or not out.strip("\n"):
        return "", False
    key, _, picked = out.partition("\n")
    return picked.strip("\n").split("\t")[0], key == "ctrl-r"


def cmd_group_move(run: Run, idents: list[str]) -> None:
    try:
        agents = move_targets(run, idents)
        if not agents:
            print("no agents selected")
            pause()
            return
        value, remember = _choose(run, len(agents))
        if not value:
            return
        name = input("new group name> ").strip() if value == NEW else ""
        if value == NEW and not name:
            return
        print(move_to_group(run, agents, value, name, remember))
    except (EOFError, KeyboardInterrupt):
        return
    run.want_reading()
    pause()
