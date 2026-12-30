"""The keys that move about and change what is listed, and the help."""

from __future__ import annotations

import os
import sys
import time

from orberad_tmux_launcher.ui.agents import (
    agent_sections,
    agents_header,
    fold_patch,
    fold_state,
    parse_query,
    visible_agents,
)
from orberad_tmux_launcher.ui.base import line
from orberad_tmux_launcher.ui.rundir import CALLBACK, Run, cached_state, current_mode
from orberad_tmux_launcher.ui.tree import tree
from orberad_tmux_launcher.ui.vim import normal_mode

TOGGLES = {"toggle-attention": "attention", "toggle-all": "all", "toggle-new": "new",
           "toggle-group": "by_group"}  # fmt: skip
RELOAD = f"reload({CALLBACK} rows)"

KEYS = """vim normal mode (the picker opens in it)
  i or /       search (type to filter; 12 jumps to line 12)
  esc          back to normal mode
  j / k        down / up
  ctrl-d / u   half page down / up
  ctrl-b / f   page up / down
  ctrl-y / e   scroll a line
  H / M / L    top / middle / bottom of the page
  gg / G       first / last
  zz           centre (sessions page)
  tab / s-tab  next / previous machine
  enter        attach or focus (machine line: new session)
  n            new tmux session on the cursor row's machine
  N            new agent: machine, resume or new, tmux session
  p or P       switch sessions / agents page (also ctrl-l / ctrl-h)
  q            quit
  ?            these keys (move the cursor to close)

agents page
  d / z / u    mark done / idle, unmark
  x x          end the agent (x asks, x again within 3 s ends it)
  alt-a        only agents that need you
  alt-m        main agents (own tmux pane) <-> all agents, subagents included
  alt-l        only agents that changed since you last looked
  alt-g        by project group <-> flat; a ── group ── line is a header, enter folds it
  alt-o        fold / unfold every group (enter folds the one under the cursor)
  alt-v        move the cursor row (or the selection, or a whole group) to a project group
  space        select the row (then B); ctrl-space works in search mode too
  B            answer the selection (or the cursor row's state section) at once: a
               preview, then text or 1/2/3; permission prompts need ! and y
"""
ASK_LINE = "  ctrl-t       ask the assistant; on an agent row it gets that agent as context\n"
ANYWHERE = """
anywhere
  ctrl-s       send text to the agent
  ctrl-p       toggle the preview
  ctrl-r       read all machines again
  alt-n        new agent on the cursor row's machine"""


def keys_text(assistant: bool = False) -> str:
    return KEYS + (ASK_LINE if assistant else "") + ANYWHERE


def cmd_keys(run: Run) -> None:
    sys.stdout.write(f"Keys\n====\n\n{keys_text(bool(run.read('run.json').get('assistant')))}\n")


def shown_rows(run: Run, query: str) -> list:
    """The rows fzf currently shows."""
    return tree(cached_state(run), query)


def cmd_filter(run: Run, query: str | None = None) -> None:
    if query is None:
        query = os.environ.get("FZF_QUERY", "")
    sys.stdout.write("".join(line(row) + "\n" for row in shown_rows(run, query)))
    sys.stdout.flush()


def _cursor() -> int:
    """The cursor's line, counted from 1; 1 when fzf does not say."""
    text = os.environ.get("FZF_POS", "")
    return int(text) if text.isdigit() and int(text) else 1


def cmd_first_pos(run: Run) -> None:
    """After each result: jump to the line whose number was typed, or, while
    searching, move the cursor from the top line to the first matching window
    or agent so Enter opens it."""
    query = os.environ.get("FZF_QUERY", "")
    terms, number = parse_query(query)
    if number is None and (not terms or _cursor() != 1):
        return
    rows = shown_rows(run, query)
    if number is not None:
        pos = next((i for i, r in enumerate(rows, 1) if r.number == number), None)
    else:
        pos = next((i for i, r in enumerate(rows, 1) if r.token[:2] in ("w-", "a-")), None)
    if pos:
        print(f"pos({pos})")


def cmd_jump(run: Run, direction: str) -> None:
    """Tab / Shift-Tab: move to the next / previous machine (wrapping): its line on the sessions
    page, the next row of another machine on the agents page."""
    rows = shown_rows(run, os.environ.get("FZF_QUERY", ""))
    cur = _cursor()
    if current_mode(run) == "agents":
        here = rows[cur - 1].host if cur <= len(rows) else ""
        wanted = [i for i, r in enumerate(rows, 1) if r.host and r.host != here]
    else:  # a wrapped summary spans several lines: only its first counts
        tokens = ["", *(r.token for r in rows)]
        wanted = [
            i
            for i in range(1, len(tokens))
            if tokens[i][:2] in ("h-", "i-") and tokens[i] != tokens[i - 1]
        ]
    if not wanted:
        return
    if direction == "next":
        target = next((m for m in wanted if m > cur), wanted[0])
    else:
        target = next((m for m in reversed(wanted) if m < cur), wanted[-1])
    print(f"pos({target})")


def header_action(run: Run) -> str:
    """Always the last action: its text runs to the end of the list and nothing in it acts."""
    return f"change-header:{agents_header(cached_state(run))}"


def cmd_mode(run: Run, target: str) -> None:
    """Switch the page or a filter and print the actions that redraw the prompt, list and
    header."""
    page = current_mode(run)
    if target in TOGGLES:
        if page != "agents":
            return
        name = TOGGLES[target]
        run.set_mode(**{name: not run.mode()[name]})
        print(f"{RELOAD}+first+{header_action(run)}")
        return
    if target == "other":
        target = "sessions" if page == "agents" else "agents"
    if target != "agents" and page == "agents":
        mark_looked(run)  # the agents page closes: what changed from now on is new
    run.set_mode(page=target, **({"shown_agents": True} if target == "agents" else {}))
    print(f"{normal_mode(target)}+{RELOAD}+first+{header_action(run)}")


def mark_looked(run: Run) -> None:
    run.set_mode(looked=time.time(), shown_agents=True)


def current_sections(state: dict) -> list[dict]:
    return agent_sections(visible_agents(state, []), state["fleet"]["groups"])


def cmd_group_fold(run: Run, target: str) -> None:
    """`all` (alt-o) folds every group, or unfolds them when all are folded; a header's token
    (Enter) flips that group."""
    if current_mode(run) != "agents" or not run.mode()["by_group"]:
        return
    state = cached_state(run)
    only = None
    if target != "all":
        row = run.row(target)
        if not row or row["type"] != "group":
            return
        only = row["id"]
    patch = fold_patch(current_sections(state), fold_state(state), only=only)
    run.set_mode(collapsed={**fold_state(state), **patch})
    print(f"{RELOAD}+{header_action(run)}")
