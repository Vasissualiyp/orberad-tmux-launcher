"""The commands that show a tmux session: exact targets, this machine or another, and new
sessions."""

from __future__ import annotations

import os
import shlex
import subprocess
from collections.abc import Collection, Mapping

from actl_tmux_launcher.openers import Target
from actl_tmux_launcher.ui.base import session_prefix

REMOTE_TERM = "xterm-256color"  # the far machine may not know this terminal's own name


def session_target(session: str, pane: str = "") -> str:
    """The exact session. A name starting with `$` would be read as a session id, so the pane
    stands for it. (A name that cleaning changed is given as `$` too.)"""
    if session.startswith("$") and pane:
        return pane
    return f"={session}:"


def window_target(session: str, window: int, pane: str = "") -> str:
    if session.startswith("$") and pane:
        return pane
    return f"={session}:{int(window)}"


def tmux_arg(word: str) -> str:
    """tmux reads a trailing ";" of an argument as the end of a command."""
    return word[:-1] + r"\;" if word.endswith(";") else word


def _chain(steps: list[list[str]]) -> list[str]:
    words: list[str] = []
    for step in steps:
        words += [*([";"] if words else []), *step]
    return words


def destination(host: str) -> str:
    from agentctl_core.hosts import inventory

    conf = inventory.get(host)
    return conf.ssh if conf and conf.transport == "ssh" else ""


def terminal_argv(conf, words: list[str]) -> list[str]:
    """A command that runs `words` on another machine with a terminal."""
    from agentctl_core.hosts import inventory, transport
    from agentctl_core.kernel.errors import Refused

    method = getattr(transport.get(conf), "terminal", None)
    if method:
        return list(method(conf, words))
    if conf.transport == "ssh" and inventory.SSH_DESTINATION.fullmatch(conf.ssh):
        program = os.environ.get("ACTL_SSH_BIN") or "ssh"
        argv = ["env", f"TERM={REMOTE_TERM}", program, "-t", "--", conf.ssh]
        return [*argv, shlex.join(words)] if words else argv
    raise Refused(
        "unsupported",
        f"{conf.name} is reached through {conf.transport}, which cannot open a terminal yet;"
        " use: actl peek REF",
    )


def _conf(host: str):
    from agentctl_core.hosts import inventory
    from agentctl_core.kernel.errors import Refused

    conf = inventory.get(host)
    if conf is None:
        raise Refused("unsupported", f"{host} is not a machine of this inventory")
    return conf


def same_server(env: Mapping[str, str], socket: str) -> bool:
    inside = env.get("TMUX", "").rsplit(",", 2)[0]
    return bool(inside) and os.path.realpath(inside) == os.path.realpath(socket)


def _local(where: list[str], env, tmux_bin: str, words: list[str], inside: bool) -> list[str]:
    argv = [tmux_bin, "-u", *where, *words]
    if inside:
        return argv
    if env.get("TMUX"):
        print("this is a tmux inside another tmux: detach it with the prefix twice")
    return ["env", "-u", "TMUX", *argv]


def attach_argv(target: Target, *, here: bool, env: Mapping[str, str], tmux_bin: str) -> list[str]:
    """The command that shows `target` in a terminal."""
    inside = here and target.local and same_server(env, target.socket)
    session = tmux_arg(session_target(target.session, target.pane))
    steps = []
    if target.window is not None:
        window = window_target(target.session, target.window, target.pane)
        steps.append(["select-window", "-t", tmux_arg(window)])
        if target.pane:
            steps.append(["select-pane", "-t", target.pane])
    steps.append(["switch-client" if inside else "attach-session", "-t", session])
    words = _chain(steps)
    if target.local:
        return _local(["-S", target.socket], env, tmux_bin, words, inside)
    return terminal_argv(_conf(target.host), ["tmux", "-u", "-S", target.socket, *words])


def new_session_name(prefix: str, taken: Collection[str]) -> str:
    """The first free "<prefix>-<n>"."""
    n = 0
    while f"{prefix}-{n}" in taken:
        n += 1
    return f"{prefix}-{n}"


def _new_local(
    socket: str, name: str, *shell: str, here: bool, env: Mapping[str, str], tmux_bin: str
) -> list[str]:
    where = ["-S", socket] if socket else []
    usual = os.path.join(env.get("TMUX_TMPDIR") or "/tmp", f"tmux-{os.getuid()}", "default")  # noqa: S108
    inside = here and same_server(env, socket or usual)
    steps = [["new-session", *(["-d"] if inside else []), "-s", name, *shell]]
    if inside:
        steps.append(["switch-client", "-t", session_target(name)])
    return _local(where, env, tmux_bin, _chain(steps), inside)


def new_session_argv(
    conf, socket: str, name: str, *, here: bool, env: Mapping[str, str], tmux_bin: str
) -> list[str]:
    """The command that starts the session `name` on a machine and shows it. `socket` "" is the
    machine's default server."""
    if conf.local:
        return _new_local(socket, name, here=here, env=env, tmux_bin=tmux_bin)
    where = ["-S", socket] if socket else []
    return terminal_argv(conf, ["tmux", "-u", *where, "new-session", "-s", name])


def proxied_session_command(
    conf, taken: Collection[str], *, here: bool, env: Mapping[str, str], tmux_bin: str
) -> tuple[list[str], str]:
    """(argv, name) for a new "<number>-N" session on this machine that runs a shell on a
    machine without tmux."""
    name = new_session_name(session_prefix(conf.number or "", conf.name), taken)
    # when the connection ends, stay in a shell so its last output can be read
    shell = (
        f"{shlex.join(terminal_argv(conf, []))}; "
        f"echo {shlex.quote(f'[the connection to {conf.name} ended]')}; "
        'exec "${SHELL:-/bin/sh}"'
    )
    return _new_local("", name, shell, here=here, env=env, tmux_bin=tmux_bin), name


def run_tmux(target: Target, words: list[str]) -> tuple[int, str]:
    """Ask or tell the server of a target; (255, "") when it cannot be reached."""
    argv = ["-u", "-S", target.socket, *(tmux_arg(w) for w in words)]
    try:
        if target.local:
            from agentctl_core.tmux.server import default_server

            from actl_tmux_launcher import settings

            booted = settings.registered().booted
            binary = default_server(booted.paths, booted.config).tmux_bin
            done = subprocess.run([binary, *argv], capture_output=True, timeout=5, check=False)
            code, out = done.returncode, done.stdout
        else:
            from agentctl_core.hosts import transport

            conf = _conf(target.host)
            code, out, _ = transport.get(conf).run(conf, ["tmux", *argv], timeout=10)
    except Exception:
        return 255, ""
    return code, out.decode("utf-8", "replace")


def reopen(rec) -> list[str]:
    """For `core.attach_openers`: the command that opens an agent's window."""
    from agentctl_core.kernel import selfcmd

    return selfcmd.actl_argv("tmux-launcher", "attach", f"{rec.host}/{rec.key}")
