"""What follows Enter, n and N: find what the chosen row stands for and give back the step
that shows it."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
from collections.abc import Callable

from actl_tmux_launcher import listing, openers, places, preview, settings
from actl_tmux_launcher.ui import base, rundir, vim
from actl_tmux_launcher.ui.tree import adopt_proxied_sessions

IDLE_PROMPT = "new session on> "
IDLE_HEADER = "enter: start a new tmux session there · esc: vim mode · q: back"
After = Callable[[], int]


def loop(booted, run: rundir.Run, env: dict, ask: Callable, here: bool) -> After | None:
    """Run fzf until a choice leads out of the list. Returns what to do once the picker's own
    processes and files are gone."""
    from agentctl_core.kernel.errors import ActlError

    while True:
        out = ask()
        if out is None:
            return None
        actions = (vim.NEW_SESSION, vim.NEW_AGENT, vim.NEW_AGENT_ON)
        action = out[0] if out[0] in actions else None
        picked = out[-1].split("\t")[0] if action is None or len(out) > 1 else ""
        row = run.row(picked) if picked else None
        try:
            after = choose(booted, run, env, action, row, here)
        except ActlError as error:
            after = None
            print(base.RED + str(error) + base.RESET, file=sys.stderr)
            _wait()
        if after:
            return after


def _wait() -> None:
    with contextlib.suppress(EOFError, KeyboardInterrupt):
        input("press Enter to go back ")


def choose(booted, run, env, action, row, here: bool) -> After | None:
    from agentctl_core.hosts import inventory

    host = (row or {}).get("host", "")  # "" when the cursor row has no machine
    if action == vim.NEW_SESSION:
        return new_session(booted, run, host or inventory.own(), here)
    if action == vim.NEW_AGENT:
        return new_agent(booted, None, here)
    if action == vim.NEW_AGENT_ON:
        return new_agent(booted, host or None, here)
    if row is None:
        return None
    kind = row["type"]
    if kind == "new-agent":
        return new_agent(booted, None, here)
    if kind == "agent":
        return open_agent(booted, run, row, here)
    if kind in ("window", "session"):
        return open_target(booted, _target(row["host"], row), here)
    if kind == "host":
        return new_session(booted, run, row["host"], here)
    if kind == "idle":
        name = choose_idle(row["hosts"], env)
        return new_session(booted, run, name, here) if name else None
    return None


def _target(host: str, place: dict, ref: str | None = None) -> openers.Target:
    """What tmux is told to show. `by_pane`: cleaning changed the session's name, so the one
    shown is not its name on the server, and may be the name of another."""
    from agentctl_core.hosts import inventory

    return openers.Target(
        host,
        host == inventory.own(),
        place["socket"],
        "$" if place["by_pane"] else place["session"],
        window=place["window"],
        pane=place["pane"],
        ref=ref,
    )


def job_for(booted, target: openers.Target, *, here: bool) -> openers.Job:
    from agentctl_core.tmux.server import default_server

    attach = places.attach_argv(
        target,
        here=here,
        env=os.environ,
        tmux_bin=default_server(booted.paths, booted.config).tmux_bin,
    )
    return openers.Job(target, openers.title_of(target), tuple(attach))


def open_target(booted, target: openers.Target, here: bool) -> After:
    job = job_for(booted, target, here=here)
    order = settings.registered().settings().openers
    return lambda: openers.show(job, order, here=here)


def acknowledge_done(run: rundir.Run, row: dict) -> None:
    """Opening an agent says it was seen."""
    if row.get("unseen"):
        with contextlib.suppress(OSError):
            subprocess.Popen(
                [*run.read("run.json")["actl"], "seen", row["ref"]],
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )


def open_agent(booted, run, row: dict, here: bool) -> After | None:
    loc = row.get("loc")
    if not loc:  # no pane to attach to: show what it said
        print(preview.agent_text(row["ref"], 40, 200))
        _wait()
        return None
    acknowledge_done(run, row)
    return open_target(booted, _target(row["host"], loc, row["ref"]), here)


def choose_idle(hosts: list[str], env: dict) -> str:
    """One of the machines without sessions; "" when the person goes back."""
    done = subprocess.run(
        [
            "fzf",
            "--with-shell",
            "sh -c",
            "--layout=reverse",
            f"--prompt={IDLE_PROMPT}",
            f"--header={IDLE_HEADER}",
            *vim.vim_bind_args(IDLE_PROMPT),
        ],
        input="\n".join(hosts).encode(),
        env=env,
        stdout=subprocess.PIPE,
        check=False,
    )
    name = done.stdout.decode("utf-8", "replace").strip()
    return name if done.returncode == 0 and name in hosts else ""


def new_session(booted, run, host: str, here: bool) -> After | None:
    """A new tmux session on a machine, named after it."""
    from agentctl_core.hosts import fleet, inventory
    from agentctl_core.kernel.errors import Refused
    from agentctl_core.tmux.server import default_server

    conf = inventory.get(host)
    if conf is None:
        return None
    hosts = run.hosts()
    data = next((h for h in hosts if h["host"] == host), {})
    if data.get("status") in ("down", "off"):
        raise Refused("host_down", f"{host} does not answer: {data.get('error', '')}")
    tmux_bin = default_server(booted.paths, booted.config).tmux_bin
    common = {"here": here, "env": os.environ, "tmux_bin": tmux_bin}
    if not conf.tmux:
        own = inventory.own()
        taken = {s["name"] for h in adopt_proxied_sessions(hosts) for s in h["sessions"]}
        argv, name = places.proxied_session_command(conf, taken, **common)
        host = own
    else:
        kept = fleet.records(max_age=float("inf"), wait=0)
        sockets = listing.sockets_for(conf, paths=booted.paths, config=booted.config, records=kept)
        found = listing.read_host(conf, sockets, tmux_bin=tmux_bin if conf.local else "tmux")
        if found["status"] != "ok":
            said = found["error"] or f"tmux is not installed on {host}"
            raise Refused("unsupported", said)
        taken = {s["name"] for s in found["sessions"]}
        name = places.new_session_name(base.session_prefix(conf.number or "", conf.name), taken)
        argv = places.new_session_argv(conf, conf.tmux_socket or "", name, **common)
    target = openers.Target(host, host == inventory.own(), "", name)
    job = openers.Job(target, openers.title_of(target), tuple(argv))
    # nothing shows a session that does not exist yet
    order = [o for o in settings.registered().settings().openers if o != "hyprland"]
    return lambda: openers.show(job, order, here=here)


def new_agent(booted, host: str | None, here: bool) -> After | None:
    from actl_tmux_launcher import newagent

    target = newagent.run(host)
    return open_target(booted, target, here) if target else None
