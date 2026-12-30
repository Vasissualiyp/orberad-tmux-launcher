"""ctrl-s: answer or message one agent. B: answer many at once. ctrl-t: ask the assistant."""

from __future__ import annotations

import os

from orberad_tmux_launcher.ui.act import agent_row, in_terminal, orberad, pause
from orberad_tmux_launcher.ui.base import BLOCKED
from orberad_tmux_launcher.ui.clean import cell
from orberad_tmux_launcher.ui.rundir import Run

SENDABLE = frozenset({"waiting_input", "error", "done"})
PREVIEWED = 15


def _asks(agent: dict) -> bool:
    """It waits for a choice, which `orberad answer` shows and takes."""
    return agent["word"] == "needs_permission" or (
        agent["word"] == "waiting_input" and agent["question"]
    )


def cmd_followup(run: Run, ident: str) -> None:
    agent = agent_row(run, ident)
    if not agent:
        return
    try:
        if _asks(agent):
            in_terminal(run, "answer", agent["ref"])
        else:
            text = input(f"send to {agent['host']}:{agent['sid']}> ").strip()
            if not text:
                return
            args = ["send", agent["ref"], "--expect-since", agent["since"], "-"]
            worked, said = orberad(run, *args, text=text)
            print("sent" if worked else said)
    except (EOFError, KeyboardInterrupt):
        return
    run.want_reading()
    pause()


def cmd_ask(run: Run, ident: str) -> None:
    if not run.read("run.json").get("assistant"):
        return
    agent = agent_row(run, ident)
    in_terminal(run, "ask", "--hold", *(["--agent", agent["ref"]] if agent else []))


# ---- many at once ----------------------------------------------------------------------------


def _section(word: str) -> str:
    if word in BLOCKED:
        return "needs you"
    return "working" if word == "background" else word


def bulk_targets(run: Run, idents: list[str]) -> list[dict]:
    """The agents of the selection; with nothing selected (FZF_SELECT_COUNT 0) every agent in
    the cursor row's state section."""
    agents = [a for a in (agent_row(run, i) for i in idents) if a and not a.get("gone")]
    if agents and os.environ.get("FZF_SELECT_COUNT", "1") == "0":
        section = _section(agents[0]["word"])
        agents = [
            a
            for a in run.fleet()["agents"]
            if not a.get("gone") and a["main"] and _section(a["word"]) == section
        ]
    return agents


def _option(agent: dict, number: str) -> str | None:
    return next((o["label"] for o in agent["options"] if str(o["n"]) == number), None)


def bulk_plan(agents: list[dict], text: str, include_permission: bool = False) -> dict:
    """Who gets `text`. waiting_input/error/done get a plain send; permission prompts only with
    include_permission and only as an answer 1/2/3; anything else is skipped with a reason."""
    plan: dict = {"send": [], "perm": [], "skipped_perm": [], "skipped": []}
    for a in agents:
        if a["word"] == "needs_permission":
            if not (include_permission and text in ("1", "2", "3")):
                plan["skipped_perm"].append(a)
            elif _option(a, text) is None:
                plan["skipped"].append((a, f"its options have no number {text}, or are unknown"))
            else:
                plan["perm"].append(a)
        elif a["word"] in SENDABLE:
            plan["send"].append(a)
        else:
            plan["skipped"].append((a, f"{a['word']}: not waiting for you"))
    return plan


def _n(n: int, noun: str) -> str:
    return f"{n} {noun}" + ("" if n == 1 else "s")


def bulk_plan_text(plan: dict, text: str) -> str:
    parts = []
    if plan["send"]:
        parts.append(f'send "{text}" to {_n(len(plan["send"]), "agent")} waiting for input')
    if plan["perm"]:
        parts.append(f'answer "{text}" on {_n(len(plan["perm"]), "permission prompt")}')
    if plan["skipped_perm"]:
        why = "press ! to include them" if text in ("1", "2", "3") else "only 1/2/3 can answer one"
        parts.append(f"{_n(len(plan['skipped_perm']), 'permission prompt')} SKIPPED ({why})")
    parts += [f"{a['sid']} skipped: {why}" for a, why in plan["skipped"]]
    return "; ".join(parts) or "nothing to send"


def bulk_run(run: Run, plan: dict, text: str):
    """One after another; a failure is reported and the rest still go. Each is guarded by the
    state the person saw, so an agent that moved since is refused by core as stale."""
    for a in plan["send"]:
        args = ["send", a["ref"], "--expect-since", a["since"], "-"]
        yield a["sid"], *orberad(run, *args, text=text)
    for a in plan["perm"]:
        args = ["answer", a["ref"], "--choice", text, f"--label={_option(a, text)}"]
        yield a["sid"], *orberad(run, *args, "--expect-since", a["since"])


def preview_block(agent: dict) -> str:
    head = f"{agent['sid']} {agent['place']} {agent['word']}"
    return head + (f"\n  {agent['attention']}" if agent["attention"] else "")


def _bulk(run: Run, agents: list[dict]) -> None:
    print(f"{len(agents)} agents:\n")
    for a in agents[:PREVIEWED]:
        print(preview_block(a))
    if len(agents) > PREVIEWED:
        print(f"… {len(agents) - PREVIEWED} more")
    include = False
    while True:
        hint = "" if include else "; ! includes permission prompts"
        text = input(f"\nanswer (text, or 1/2/3{hint})> ").strip()
        if text == "!" and not include:
            include = True
            continue
        if not text:
            return
        plan = bulk_plan(agents, text, include)
        print(cell(bulk_plan_text(plan, text), 2000))
        if not (plan["send"] or plan["perm"]):
            break
        if input("go? y/n> ").strip().lower() != "y":
            return
        if plan["perm"]:
            what = f"really answer {_n(len(plan['perm']), 'permission prompt')} with {text}? y/n> "
            if input(what).strip().lower() != "y":
                return
        for sid, worked, said in bulk_run(run, plan, text):
            print(f"{sid}: {'ok' if worked else said}")
        run.want_reading()
        break
    pause()


def cmd_bulk(run: Run, idents: list[str]) -> None:
    """Shows who would get what first; permission prompts are skipped unless ! is typed and
    confirmed again, and are only ever answered through `orberad answer`."""
    try:
        agents = bulk_targets(run, idents)
        if not agents:
            print("no agents selected")
            pause()
            return
        _bulk(run, agents)
    except (EOFError, KeyboardInterrupt):
        return
