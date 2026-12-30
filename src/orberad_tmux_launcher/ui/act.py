"""d / z / u and x x on the agents page. The row changes at once; `orberad` is run by a detached
process, and a command that fails brings the row back and says why. Core's own rules decide:
this adds no right."""

from __future__ import annotations

import contextlib
import os
import subprocess
import sys
import time
from pathlib import Path

from orberad_tmux_launcher.ui.clean import cell
from orberad_tmux_launcher.ui.keys import RELOAD, header_action
from orberad_tmux_launcher.ui.rundir import CALLBACK, Run, patch_cached, post_fzf
from orberad_tmux_launcher.ui.vim import MARK_KEYS

# x on the agents page ends the agent. That cannot be undone, so the first x only asks (in the
# header) and a second x on the same row within KILL_WINDOW does it.
KILL_WINDOW = 3
TIMEOUT_S = 120


def orberad(run: Run, *args: str, text: str | None = None) -> tuple[bool, str]:
    """(worked, the last line said on stderr)."""
    argv = [*run.read("run.json")["orberad"], *args]
    try:
        done = subprocess.run(
            argv,
            input=None if text is None else text.encode(),
            stdin=subprocess.DEVNULL if text is None else None,
            capture_output=True,
            timeout=TIMEOUT_S,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, cell(error, 200)
    said = [s for s in done.stderr.decode("utf-8", "replace").splitlines() if s.strip()]
    last = cell(said[-1], 200) if said else f"code {done.returncode}"
    return done.returncode == 0, last


def detach(run: Run, *command: str) -> None:
    """Run a callback that outlives this one. It loses its parents, and with them what tells
    core that an agent runs it: said in the environment unless this picker runs the callback.
    (Inside an agent the picker itself has said it.)"""
    script = str(Path(__file__).with_name("cb.py"))
    env = dict(os.environ)
    if not _under(run.read("run.json").get("pid")):
        env["ORBERAD_AGENT"] = "unknown"
    subprocess.Popen(
        [sys.executable, "-P", "-S", script, str(run.path), *command],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
        env=env,
    )


def _under(wanted: object) -> bool:
    """Whether the process `wanted` is an ancestor of this one. Without /proc, where core sees
    no agent by its parents either, there is nothing to lose: yes."""
    if not os.path.exists("/proc/self/stat"):
        return True
    pid = os.getppid()
    while pid > 1:
        if pid == wanted:
            return True
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(errors="replace")
        except OSError:
            return False
        pid = int(stat.rsplit(")", 1)[1].split()[1])
    return False


def fzf_note(text: str) -> None:
    """Reload fzf and show text in its header (from a background process)."""
    post_fzf(f"reload({CALLBACK} rows)+change-header:⚠ {cell(' '.join(text.split()), 200)}")


def agent_row(run: Run, ident: str) -> dict | None:
    row = run.row(ident) if ident else None
    return row if row and row["type"] == "agent" else None


def cmd_mark(run: Run, key: str, ident: str) -> None:
    """fzf transform for d / z / u."""
    agent = agent_row(run, ident)
    if not agent:
        return
    state = MARK_KEYS[key]

    def change(found: dict) -> None:
        found.setdefault("was", found["word"])
        found["word"] = state or found["was"]

    patch_cached(run, agent["ref"], change)
    detach(run, "apply-mark", ident, state or "-")
    print(f"{RELOAD}+{header_action(run)}")


def cmd_mark_apply(run: Run, ident: str, state: str) -> None:
    """Background half of cmd_mark."""
    agent = agent_row(run, ident)
    if not agent:
        return
    words = ["unmark", agent["ref"]] if state == "-" else ["mark", agent["ref"], state]
    worked, said = orberad(run, *words)
    if not worked:
        patch_cached(run, agent["ref"], lambda a: a.update(word=a.get("was", a["word"])))
        fzf_note(f"mark failed: {said}")
    run.want_reading()


def cmd_kill(run: Run, ident: str) -> None:
    """fzf transform for x."""
    agent = agent_row(run, ident)
    if not agent or agent.get("gone"):
        return
    armed = run.read("kill.json")
    now = time.time()
    if armed.get("token") != ident or now - armed.get("at", 0) > KILL_WINDOW:
        run.write("kill.json", {"token": ident, "at": now})
        where = f"{agent['kind']} on {agent['host']}, {agent['place']}"
        note = cell(f"x again ends {agent['sid']} ({where}); any other key keeps it", 200)
        print(f"change-header:⚠ {note}")
        return
    run.write("kill.json", {})
    patch_cached(run, agent["ref"], lambda a: a.update(gone=True))
    detach(run, "apply-kill", ident)
    print(f"{RELOAD}+{header_action(run)}")


def cmd_kill_apply(run: Run, ident: str) -> None:
    """Background half of cmd_kill."""
    agent = agent_row(run, ident)
    if not agent:
        return
    args = ["kill", agent["ref"], "--yes", "--expect-since", agent["since"]]
    worked, said = orberad(run, *args)
    if not worked:
        patch_cached(run, agent["ref"], lambda a: a.pop("gone", None))
        fzf_note(f"kill failed: {said}")
    run.want_reading()


def pause(prompt: str = "enter to close") -> None:
    """Keep what was printed on the screen until the person has read it."""
    with contextlib.suppress(EOFError, KeyboardInterrupt):
        input(f"\033[2m{prompt}\033[0m")


def in_terminal(run: Run, *args: str) -> int:
    """A command that talks to the person in this terminal."""
    try:
        return subprocess.run([*run.read("run.json")["orberad"], *args], check=False).returncode
    except (OSError, KeyboardInterrupt):
        return 1
