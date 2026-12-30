"""Starting an agent from the picker: machine -> kind -> resume or new -> directory -> tmux
session. Each step is a small fzf; escape cancels."""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import time

from actl_tmux_launcher import attach, openers
from actl_tmux_launcher.ui.base import DIM, GREEN, RESET
from actl_tmux_launcher.ui.clean import cell, fit, width

NEW_ROW = "＋ new session"
DIR = "\033[1;36m"
RECENT = 200
PLACE_CELLS = 28


def _fzf(args: list[str], text: str) -> subprocess.CompletedProcess:
    env = {**os.environ, "FZF_DEFAULT_OPTS": "", "FZF_DEFAULT_OPTS_FILE": ""}
    # --sync: nothing is drawn before every row is read. Without it Enter, pressed as soon as the
    # question shows, finds no row and cancels.
    return subprocess.run(
        ["fzf", "--layout=reverse", "--sync", *args],
        input=text.encode(),
        stdout=subprocess.PIPE,
        env=env,
        check=False,
    )


def _has_fzf() -> bool:
    return bool(shutil.which("fzf")) and sys.stdin.isatty()


def choose(title: str, labels: list[str], default: int = 0) -> int | None:
    """Index of the chosen label, or None when cancelled. fzf when available, else numbered
    input()."""
    if _has_fzf():
        lines = "\n".join(f"{i}\t{label}" for i, label in enumerate(labels))
        args = ["--ansi", "--delimiter", "\t", "--with-nth", "2..", "--header", title, "--no-sort"]
        p = _fzf(args, lines)
        picked = p.stdout.decode("utf-8", "replace")
        return int(picked.split("\t")[0]) if p.returncode == 0 and picked.strip() else None
    print(title)
    for i, label in enumerate(labels, 1):
        print(f"  {i}. {label}")
    try:
        answer = input(f"choice [{default + 1}]: ").strip()
    except EOFError:
        return None
    if not answer:
        return default
    return int(answer) - 1 if answer.isdigit() and 1 <= int(answer) <= len(labels) else None


def readline_complete(host: str, suggestions: list[str]):
    """Tab completes a path in input(): the suggestions first, then the subdirectories on
    `host`. Returns the function that puts readline back the way it was."""
    try:
        import readline
    except ImportError:
        return lambda: None
    from agentctl_core.hosts import route
    from agentctl_core.kernel.errors import ActlError

    old, delims = readline.get_completer(), readline.get_completer_delims()
    matches: list[str] = []

    def complete(text, state):
        if state == 0:
            matches[:] = [p for p in suggestions if p.startswith(text) and p != text]
            if "/" in text or text.startswith("~"):
                try:
                    listed = route.complete_dir(host, text).entries
                except ActlError:
                    listed = ()
                stem = text[: text.rfind("/") + 1]
                matches.extend(
                    stem + cell(n) + "/" for n in listed if stem + n + "/" not in matches
                )
        return matches[state] if state < len(matches) else None

    readline.set_completer(complete)
    readline.set_completer_delims(" \t\n")
    readline.parse_and_bind("tab: complete")

    def undo():
        readline.set_completer(old)
        readline.set_completer_delims(delims)

    return undo


def ask_directory(suggestions: list[str], host: str = "", note: str = "") -> str | None:
    """A path: fzf's query or highlighted suggestion, else input(). `note` says why it is asked
    again."""
    if _has_fzf():
        header = f"directory on {host}: type a path or pick one (Enter on empty = ~)"
        header = f"{note}\n{header}" if note else header
        p = _fzf(["--print-query", "--header", header], "\n".join(["~", *suggestions]))
        if p.returncode not in (0, 1):
            return None
        typed, row, *_ = [*p.stdout.decode("utf-8", "replace").split("\n"), "", ""]
        # Enter can come before the list is filtered: the row is then one from before the typing
        if typed and row and _fzf([f"--filter={typed}"], row).returncode != 0:
            row = ""
        return row or typed or "~"
    if note:
        print(note)
    for s in suggestions[:8]:
        print("  " + s)
    undo = readline_complete(host, suggestions)
    try:
        return input("directory [~]: ").strip() or "~"
    except EOFError:
        return None
    finally:
        undo()


# ---- the rows of each step -------------------------------------------------------------------


def host_choices(confs: list, own: str) -> list[dict]:
    """The machines an agent can be started on, this one first."""
    mine = [
        c
        for c in confs
        if c.mode not in ("off", "agentless") and c.interactive and c.tmux and not c.error
    ]
    mine.sort(key=lambda c: c.name != own)
    return [
        {"name": c.name, "label": c.name + (" (this machine)" if c.name == own else "")}
        for c in mine
    ]


def age(epoch: float | None, now: float | None = None) -> str:
    secs = max(0, (time.time() if now is None else now) - float(epoch or 0))
    for unit, n in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= n:
            return f"{int(secs // n)}{unit}"
    return f"{int(secs)}s"


def norm(path: str | None) -> str:
    path = (path or "").rstrip("/")
    m = re.match(r"(?:/home|/Users)/[^/]+", path)
    return "~" + path[m.end() :] if m else path


def _place(cwd: str) -> str:
    return cell(norm(cwd).rsplit("/", 1)[-1] or cwd, 60)


def resume_rows(sessions: list, now: float | None = None) -> list[dict]:
    """First row is "new session" (the default); `value` is the session to resume, or None."""
    from agentctl_core.kernel.clock import parse

    rows = [{"label": NEW_ROW, "value": None, "ref": None}]
    size = min(PLACE_CELLS, max((width(_place(s.cwd)) for s in sessions), default=0))
    for s in sessions:
        label = (
            f"{DIM}{age(parse(s.ts), now):>3}{RESET} {DIR}{fit(_place(s.cwd), size)}{RESET}"
            f"  {cell(s.title, 120)}"
        )
        if s.ref:
            label += f"  {GREEN}● open{RESET}"
        rows.append({"label": label, "value": s.session_id, "ref": s.ref, "cwd": s.cwd})
    return rows


def directories(sessions: list) -> list[str]:
    return list(dict.fromkeys(s.cwd for s in sessions if s.cwd))


def directory_suggestions(options, sessions: list, host: str) -> list[str]:
    """The directories agents were started in lately, then the projects, then the ones the
    past sessions ran in."""
    paths = [r.get("path", "") for r in options.recent if r.get("host") in (host, None)]
    paths += [p.get("path", "") for p in options.projects if p.get("host") in (host, None)]
    paths += directories(sessions)
    return list(dict.fromkeys(cell(norm(p), 200) for p in paths if p))


def tmux_rows(names: list[str], next_name: str) -> list[dict]:
    """First row creates a tmux session."""
    new = f"＋ new tmux session ({cell(next_name, 80)})" if next_name else "＋ new tmux session"
    return [{"label": new, "value": None}, *({"label": cell(n, 80), "value": n} for n in names)]


def plan(kind: str, resume_row: dict, cwd: str | None, tmux_value: str | None):
    """Answers to the flow -> ('attach', ref) for an open session, else ('new', the fields of
    the start)."""
    if resume_row.get("ref"):
        return "attach", resume_row["ref"]
    fields = {"kind": kind, "tmux_session": tmux_value}
    if resume_row.get("value"):
        fields["resume"] = resume_row["value"]
        fields["cwd"] = resume_row.get("cwd") or "~"
    else:
        fields["cwd"] = cwd or "~"
    return "new", fields


# ---- the flow --------------------------------------------------------------------------------


def _pick(choose, title: str, rows: list[dict]) -> dict | None:
    i = choose(title, [r["label"] for r in rows])
    return None if i is None or not 0 <= i < len(rows) else rows[i]


def _directory(ask_dir, host: str, suggestions: list[str]) -> str | None:
    from agentctl_core.hosts import route

    note = ""
    while True:
        cwd = ask_dir(suggestions, host, note)
        # a trailing "/" asks about the directory itself, not about its parent
        if cwd is None or route.complete_dir(host, f"{cwd.rstrip('/')}/").exists is not False:
            return cwd
        note = f"{cell(cwd, 200)} does not exist on {host}"


def _ask(host: str | None, choose, ask_dir):
    """The answers of the person: ('attach', ref), ('new', fields) or None when cancelled."""
    from agentctl_core.hosts import inventory, route

    if not host:
        rows = host_choices(inventory.hosts(), inventory.own())
        picked = _pick(choose, "new agent: which machine?", rows)
        if not picked:
            return None
        host = picked["name"]
    # another machine may need seconds to answer, and the screen is empty meanwhile
    print(f"reading {host}...", flush=True)
    options = route.start_options(host)
    kinds = sorted(options.kinds, key=lambda k: not k.default)
    labels = [{"label": cell(k.label, 60), "kind": k} for k in kinds]
    picked = _pick(choose, f"new agent on {host}: which kind?", labels)
    if not picked:
        return None
    kind = picked["kind"]
    print(f"reading {host}...", flush=True)
    options = route.start_options(host, kind=kind.id)
    past = list(route.sessions(host=host, kind=kind.id, limit=RECENT).sessions)
    row: dict | None = {"value": None, "ref": None}
    if "resume" in kind.caps:
        title = f"{kind.id} on {host}: resume a recent session, or Enter for a new one"
        row = _pick(choose, title, resume_rows(past))
    if row is None:
        return None
    cwd = None
    if row["value"] is None:
        cwd = _directory(ask_dir, host, directory_suggestions(options, past, host))
        if cwd is None:
            return None
    tmux_value = None
    if not row["ref"]:
        title = f"tmux session on {host}: Enter for a new one, or add a window to an existing one"
        chosen = _pick(choose, title, tmux_rows(list(options.tmux_sessions), options.next_session))
        if chosen is None:
            return None
        tmux_value = chosen["value"]
    action, payload = plan(kind.id, row, cwd, tmux_value)
    return action, payload, host


def _start(action: str, payload, host: str):
    from agentctl_core import groups
    from agentctl_core.agents import rails
    from agentctl_core.hosts import inventory, route
    from agentctl_core.model.actions import StartSpec

    if action == "attach":
        return attach.target_of(route.resolve(payload))
    far = None if host == inventory.own() else host
    result = groups.start(StartSpec(actor=rails.cli_actor(), host=far, **payload))
    if result.join_error:
        print(cell(result.join_error.get("text"), 300), file=sys.stderr)
    target = attach.target_of(result.agent)
    if target is None:
        print("the agent was started without a tmux pane")
    return target


def run(host: str | None = None, choose=choose, ask_dir=ask_directory) -> openers.Target | None:
    """Walk the flow; the pane to show, or None when cancelled or failed."""
    from agentctl_core.kernel.errors import ActlError

    try:
        answers = _ask(host, choose, ask_dir)
        return _start(*answers) if answers else None
    except ActlError as error:
        print(cell(error, 400))
        with contextlib.suppress(EOFError, KeyboardInterrupt):
            input("press Enter to go back ")
    except (EOFError, KeyboardInterrupt):
        pass
    return None
