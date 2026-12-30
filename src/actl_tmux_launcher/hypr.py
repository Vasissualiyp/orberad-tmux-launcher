"""Finding the Hyprland window that already shows a session, and going to it.

The only outside value that reaches hyprctl is a window address, which is checked; cursor
positions are numbers."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess

ADDRESS = re.compile(r"0x[0-9a-fA-F]+")


def hypr_env() -> dict[str, str]:
    """The environment hyprctl needs. A process started from a script, ssh or a stripped
    environment may lack HYPRLAND_INSTANCE_SIGNATURE; find the live instance's socket instead."""
    env = dict(os.environ)
    runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    env["XDG_RUNTIME_DIR"] = runtime
    if not env.get("HYPRLAND_INSTANCE_SIGNATURE"):
        try:
            found = [
                (os.stat(os.path.join(runtime, "hypr", d, ".socket.sock")).st_mtime, d)
                for d in os.listdir(os.path.join(runtime, "hypr"))
                if os.path.exists(os.path.join(runtime, "hypr", d, ".socket.sock"))
            ]
        except OSError:
            found = []
        if found:
            env["HYPRLAND_INSTANCE_SIGNATURE"] = max(found)[1]
    return env


def _run(*args: str) -> subprocess.CompletedProcess | str:
    """hyprctl's answer, or why there is none."""
    program = shutil.which("hyprctl")
    if not program:
        return "hyprctl is not installed"
    try:
        return subprocess.run(
            [program, *args],
            capture_output=True,
            text=True,
            errors="replace",
            timeout=2,
            env=hypr_env(),
            check=False,
        )
    except OSError as exc:
        return f"hyprctl cannot run: {exc}"
    except subprocess.TimeoutExpired:
        return f"hyprctl {args[0]} timed out"


def hyprctl(*args: str) -> int | None:
    """hyprctl's return code (None if it cannot run)."""
    done = _run(*args)
    return None if isinstance(done, str) else done.returncode


def hypr_clients(why: list[str] | None = None) -> list[dict]:
    """Hyprland's clients, or [] when not running under Hyprland. why: a list that receives the
    reason when the answer is empty because hyprctl failed (for the focus log)."""

    def fail(reason):
        if why is not None:
            why.append(reason)
        return []

    p = _run("clients", "-j")
    if isinstance(p, str):
        return fail(p)
    if p.returncode != 0:
        return fail(f"hyprctl clients rc={p.returncode}: {(p.stderr or p.stdout).strip()[:120]}")
    try:
        clients = json.loads(p.stdout)
    except (ValueError, RecursionError):
        return fail("hyprctl clients: not JSON: " + p.stdout[:80])
    if not isinstance(clients, list):
        return fail("hyprctl clients: not a list")
    return [c for c in clients if isinstance(c, dict)]


def process_tty(pid: int) -> str | None:
    try:
        return os.readlink(f"/proc/{pid}/fd/0")
    except OSError:
        return None


def descendant_pids(pid: int, depth: int = 4) -> set[int]:
    """The process and its children (a few levels deep), for TTY matching."""
    seen, frontier = {pid}, [pid]
    for _ in range(depth):
        nxt = []
        for p in frontier:
            try:
                with open(f"/proc/{p}/task/{p}/children") as f:
                    kids = [int(k) for k in f.read().split()]
            except (OSError, ValueError):
                continue
            for kid in kids:
                if kid not in seen:
                    seen.add(kid)
                    nxt.append(kid)
        frontier = nxt
    return seen


def hypr_tty_map() -> dict[str, str]:
    """tty -> Hyprland address for terminal windows with a single OS window."""
    by_pid: dict[int, list[dict]] = {}
    for c in hypr_clients():
        if isinstance(c.get("pid"), int) and c["pid"] > 0:
            by_pid.setdefault(c["pid"], []).append(c)
    mapping: dict[str, str] = {}
    for pid, clients in by_pid.items():
        if len(clients) != 1:  # one process with several windows: ambiguous
            continue
        address = clients[0].get("address")
        if not address:
            continue
        for p in descendant_pids(pid):
            tty = process_tty(p)
            if tty:
                mapping.setdefault(tty, address)
    return mapping


def process_command(pid: int) -> str:
    try:
        with open(f"/proc/{pid}/cmdline", "rb") as f:
            return f.read().replace(b"\0", b" ").decode(errors="replace")
    except OSError:
        return ""


def _same_server(cmd: str, socket: str) -> bool:
    """Another server of that machine may have a session of the same name. `cmd` ends with the
    session; without -S or -L tmux means the server "default"."""
    named = re.search(r"(?:^|\s)-([SL])\s+'?([^\s']+)", cmd.rpartition("tmux ")[2])
    if named and named[1] == "S":
        return named[2] == socket
    return os.path.basename(socket or "default") == (named[2] if named else "default")


def hypr_attach_window(destination: str, wanted) -> str | None:
    """Address of the Hyprland window running an ssh to `destination` that attaches the target
    (titles are unreliable: tmux rewrites them), or None. Searched by command line, so a window
    opened earlier is found whatever its title became."""
    if not destination:
        return None
    session = wanted.pane if wanted.session.startswith("$") else wanted.session
    # `-t =S:`, `-t S`, `-s S`; S may be quoted for the far shell and followed by :window
    target = re.compile(r"\s-[ts]\s+'?=?" + re.escape(session) + r"(?![\w.-])")
    host = re.compile(r"(?<![\w.@-])" + re.escape(destination) + r"(?![\w.-])")
    for c in hypr_clients():
        if not (isinstance(c.get("pid"), int) and c.get("address")):
            continue
        for p in descendant_pids(c["pid"], depth=5):
            cmd = process_command(p)
            found = target.search(cmd) if "tmux" in cmd and host.search(cmd) else None
            if found and _same_server(cmd[: found.end()], wanted.socket):
                return c["address"]
    return None


def hypr_focus(address: str) -> bool:
    """Focus a window; Hyprland switches to its workspace. Newer Hyprland takes Lua dispatchers
    through `hyprctl eval` and rejects `hyprctl dispatch focuswindow address:X`, older ones the
    other way round, so both are tried."""
    if not ADDRESS.fullmatch(address or ""):
        return False
    if hyprctl("eval", f'hl.dispatch(hl.dsp.focus({{ window = "address:{address}" }}))') == 0:
        return True
    return hyprctl("dispatch", "focuswindow", f"address:{address}") == 0


def hypr_move_cursor(x: int, y: int) -> None:
    move = f"hl.dispatch(hl.dsp.cursor.move({{ x = {int(x)}, y = {int(y)} }}))"
    if hyprctl("eval", move) != 0:
        hyprctl("dispatch", "movecursor", str(int(x)), str(int(y)))


def focus_address(address: str) -> bool:
    """Focus a window and put the cursor in its middle."""
    if not hypr_focus(address):
        return False
    win = next((c for c in hypr_clients() if c.get("address") == address), None)
    try:
        (x, y), (w, h) = win["at"], win["size"]
        hypr_move_cursor(int(x) + int(w) // 2, int(y) + int(h) // 2)
    except (TypeError, KeyError, ValueError):
        pass  # the window is focused; only the cursor stays
    return True
