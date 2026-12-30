"""The picker: fzf over the run directory, a fetcher beside it, and what follows Enter."""

from __future__ import annotations

import contextlib
import os
import secrets
import shlex
import shutil
import signal
import socket
import subprocess
import sys
from pathlib import Path

from orberad_tmux_launcher import collect, doctor, follow, settings
from orberad_tmux_launcher.ui import base, rundir, tree, vim
from orberad_tmux_launcher.ui.agents import agents_header
from orberad_tmux_launcher.ui.keys import mark_looked

NO_FZF = "the picker needs fzf 0.54 or newer (found: {}). Without it: orberad tmux-launcher list"
ENDED_BY = (signal.SIGHUP, signal.SIGTERM)
CALL = f"transform:{rundir.CALLBACK}"


def _run_callback(command: str) -> str:
    return f"{CALL} {command}"


def preview_window(shape: str) -> str:
    """`shape`: right, down, off or auto (beside the list, under it when fzf gets narrow)."""
    down = "down,45%,follow,border-top"
    right = f"right,{base.PREVIEW_PERCENT}%,follow,border-left"
    if shape == "down":
        return down
    if shape == "off":
        return f"{right},hidden"
    if shape == "right":
        return right
    return f"{right},<{base.NARROW_COLUMNS}({down})"


def binds(assistant: bool) -> list[str]:
    """Every binding of the picker: constant strings, a row is named only by its token."""
    call = rundir.CALLBACK
    found = {
        "ctrl-p": "toggle-preview",
        # ? shows the help from its start; the next move of the cursor follows the end again.
        # Only that one: the action would also bring back a preview hidden with ctrl-p.
        "start": "unbind(focus)",
        "focus": "change-preview-window(follow)+unbind(focus)",
        "change": f"reload({call} rows)+first",
        "result": _run_callback("first-pos"),
        "ctrl-r": _run_callback("refetch"),
        "tab": _run_callback("jump next"),
        "btab": _run_callback("jump prev"),
        "ctrl-l": _run_callback("page agents"),
        "ctrl-h": _run_callback("page sessions"),
        "alt-a": _run_callback("toggle attention"),
        "alt-m": _run_callback("toggle all"),
        "alt-l": _run_callback("toggle new"),
        "alt-g": _run_callback("toggle group"),
        "alt-o": _run_callback("fold all"),
        "alt-v": f"execute({call} move {{+1}})+reload({call} rows)",
        "enter": _run_callback("enter {1}"),
        "alt-n": f"print({vim.NEW_AGENT_ON})+accept",
        "ctrl-space": "toggle+down",
        "ctrl-s": f"execute({call} reply {{1}})+reload({call} rows)",
    }
    if assistant:
        found["ctrl-t"] = f"execute({call} ask {{1}})"
    args: list[str] = []
    for key, action in found.items():
        args += ["--bind", f"{key}:{action}"]
    return args + vim.vim_bind_args(mode_aware=True)


def fzf_argv(run: rundir.Run, port: int, page: str, shape: str) -> list[str]:
    state = rundir.cached_state(run)
    return [
        "fzf",
        "--with-shell",
        "sh -c",
        "--ansi",
        "--disabled",
        "--multi",
        "--layout=reverse",
        "--delimiter=\t",
        "--with-nth=2..",
        "--info=inline-right",
        f"--listen=127.0.0.1:{port}",
        f"--prompt={vim.NORMAL_PROMPTS[page]}",
        "--header=" + agents_header(state),
        "--preview",
        f"{rundir.CALLBACK} preview {{1}}",
        f"--preview-window={preview_window(shape)}",
        *binds(bool(state["run"].get("assistant"))),
    ]


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def assistant_configured(booted) -> bool:
    try:
        client = booted.services.get("command-bridge.client", ">=1,<2")
        return bool(client and client.status().get("configured"))
    except Exception:
        return False


def write_callback(run: rundir.Run) -> None:
    script = Path(rundir.__file__).with_name("cb.py")
    command = f"{shlex.quote(sys.executable)} -P -S {shlex.quote(str(script))}"
    rundir.write_text(run.path / "c", f'#!/bin/sh\nexec {command} "${rundir.ENV}" "$@"\n')


def prepare(booted, run: rundir.Run, found: settings.Settings, page: str) -> None:
    """Fill the run directory before fzf starts."""
    from orberad.kernel import selfcmd
    from orberad.tmux.server import default_server

    store = settings.registered().store("ui").read()
    run.write(
        "run.json",
        {
            "pid": os.getpid(),
            "orberad": selfcmd.orberad_argv(),
            "assistant": assistant_configured(booted),
            "refresh_s": found.refresh_s,
            "tmux_bin": default_server(booted.paths, booted.config).tmux_bin,
            "last_look": store.get("last_look", 0),
            "pycache": str(settings.cache_dir(booted.paths) / "pyc"),
        },
    )
    run.write(
        "mode.json",
        {
            **rundir.MODE,
            "page": page,
            "by_group": bool(store.get("by_group")),
            "collapsed": store.get("collapsed") or {},
            "shown_agents": page == "agents",
        },
    )
    settings.private_dir(settings.cache_dir(booted.paths))
    collect.seed_from_last(booted, run)
    write_callback(run)


def first_screen(run: rundir.Run, query: str) -> None:
    """The first page, rendered here: it then waits for no process of its own."""
    size = shutil.get_terminal_size()
    old = {k: os.environ.get(k) for k in ("FZF_COLUMNS", "FZF_LINES")}
    os.environ.update(FZF_COLUMNS=str(size.columns), FZF_LINES=str(size.lines))
    try:
        rows = tree.tree(rundir.cached_state(run), query)
    finally:
        for key, value in old.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
    rundir.write_text(run.path / "initial", "".join(base.line(r) + "\n" for r in rows))


def save_view(run: rundir.Run) -> None:
    mode = run.mode()
    if mode["page"] == "agents":
        mark_looked(run)  # the agents page closes with the picker
        mode = run.mode()

    def change(data: dict) -> dict:
        data = {**data, "by_group": mode["by_group"], "collapsed": mode["collapsed"]}
        if mode.get("shown_agents") and mode.get("looked"):
            data["last_look"] = mode["looked"]
        return data

    with contextlib.suppress(Exception):  # the view choices are not worth a failure
        settings.registered().store("ui").update(change)


def fzf_env(run: rundir.Run, port: int, shape: str) -> dict[str, str]:
    return dict(
        os.environ,
        # a person's own options would rebind keys and break the list
        FZF_DEFAULT_OPTS="",
        FZF_DEFAULT_OPTS_FILE="",
        FZF_DEFAULT_COMMAND=f'cat "${rundir.ENV}/initial"',
        FZF_API_KEY=secrets.token_urlsafe(24),
        SHELL="/bin/sh",
        **{rundir.ENV: str(run.path), rundir.PORT_ENV: str(port)},
        ORBERAD_TMUX_LAUNCHER_PREVIEW=shape,
    )


def start_fetcher(run: rundir.Run, env: dict[str, str]) -> subprocess.Popen:
    from orberad.kernel import selfcmd

    rundir.write_text(run.path / "fetch.log", "")
    with open(run.path / "fetch.log", "ab") as log:
        return subprocess.Popen(
            selfcmd.orberad_argv("tmux-launcher", "_fetch"),
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=log,
        )


def stop(process: subprocess.Popen) -> None:
    process.terminate()
    try:
        process.wait(1)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def _end(number: int, _frame) -> None:
    """The terminal was closed, or somebody ends the picker: leave through `finally`."""
    for each in ENDED_BY:
        signal.signal(each, signal.SIG_IGN)
    raise SystemExit(128 + number)


def run_picker(booted, *, page: str | None, here: bool, query: str = "") -> int:
    from orberad.agents import rails

    version = doctor.fzf_version()
    if not doctor.fzf_usable(version):
        print(NO_FZF.format(version or "none"), file=sys.stderr)
        return 1
    if not rails.cli_actor().human:
        # a detached child loses its parents: say it in the environment (this only takes away)
        os.environ.setdefault("ORBERAD_AGENT", "unknown")
    found = settings.registered().settings()
    page = page or found.start_page
    size = shutil.get_terminal_size()
    shape = found.preview
    if shape == "auto" and base.stacked(size.columns, size.lines):
        shape = "down"
    for number in ENDED_BY:
        signal.signal(number, _end)
    run = rundir.Run.create()
    fetcher = None
    try:
        prepare(booted, run, found, page)
        port = free_port()
        env = fzf_env(run, port, shape)
        fetcher = start_fetcher(run, env)
        after = follow.loop(booted, run, env, lambda: _fzf(run, port, shape, env, query), here)
    finally:
        if fetcher:
            stop(fetcher)
        save_view(run)
        run.remove()
    for number in ENDED_BY:
        signal.signal(number, signal.SIG_DFL)
    return after() if after else 0


def _fzf(run, port, shape, env, query) -> list[str] | None:
    """One round of fzf: the lines it printed, None when the person closed it."""
    first_screen(run, query)
    argv = fzf_argv(run, port, run.mode()["page"], shape)
    if query:
        argv += [f"--query={query}"]
    process = subprocess.Popen(argv, env=env, stdout=subprocess.PIPE)
    try:
        out = process.communicate()[0].decode("utf-8", "replace").rstrip("\n")
    finally:
        stop(process)  # it gives the terminal back when it is told to end
    if process.returncode != 0 or not out.strip():
        return None
    return out.split("\n")
