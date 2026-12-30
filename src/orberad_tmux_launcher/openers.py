"""Openers show an attached terminal: go to the window that has it, or open a new one.

Another plugin may add one to the point `tmux-launcher.openers`."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass

POINT = "tmux-launcher.openers"
FOCUS_LOG_BYTES = 50_000
KITTY_CLASS = "orberad-tmux-launcher"
START_S = 0.3


@dataclass(frozen=True)
class Target:
    host: str
    local: bool
    socket: str
    session: str
    window: int | None = None
    pane: str = ""
    ref: str | None = None


@dataclass(frozen=True)
class Job:  # what an opener gets
    target: Target
    title: str  # cleaned, "box2: builds"
    attach: tuple[str, ...]  # a full command that shows it in any terminal


@dataclass(frozen=True)
class Opener:
    id: str
    label: str
    missing: Callable[[], str]  # "" when usable now, else why not
    open: Callable[[Job], bool]  # True: it is shown. False: try the next one


# ---- what was opened, and why ----------------------------------------------------------------


def _cache():
    from orberad_tmux_launcher import settings

    return settings.private_dir(settings.cache_dir(settings.registered().paths))


def focus_log(text: str) -> None:
    """One line per focus decision (kept small): why a session got a new window instead of the
    existing one is otherwise invisible."""
    try:
        path = _cache() / "focus.log"
        if path.exists() and path.stat().st_size > FOCUS_LOG_BYTES:
            os.replace(path, path.with_name("focus.log.1"))
        line = re.sub(r"[\x00-\x1f\x7f-\x9f]+", " ", text)
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT | os.O_NOFOLLOW, 0o600)
        with os.fdopen(fd, "a", encoding="utf-8", errors="replace") as f:
            f.write(time.strftime("%F %T ") + line + "\n")
    except OSError:
        pass


def _windows() -> dict:
    from orberad_tmux_launcher.ui.rundir import read_json

    return read_json(_cache() / "windows.json")


def _key(target: Target) -> str:
    """Two servers of one machine may have a session of the same name."""
    pane = target.pane if target.session.startswith("$") else ""
    return "\0".join((target.host, target.socket, target.session, pane))


def remember_window(key: str, pid: int) -> None:
    """{_key: pid} of windows opened here, so the next attach can find them by pid
    whatever their title or command line looks like."""
    from orberad_tmux_launcher.ui.rundir import write_json

    try:
        kept = {k: v for k, v in _windows().items() if os.path.exists(f"/proc/{v}")}
        kept[key] = pid
        write_json(_cache() / "windows.json", kept)
    except OSError:
        pass


def tracked_window(key: str) -> str | None:
    """Address of the Hyprland window of a process opened here for key, if still open."""
    from orberad_tmux_launcher import hypr

    try:
        pid = _windows().get(key)
    except OSError:
        return None
    if not pid or not os.path.exists(f"/proc/{pid}"):
        return None
    return next((c.get("address") for c in hypr.hypr_clients() if c.get("pid") == pid), None)


# ---- hyprland: go to the window that shows it ------------------------------------------------


def _hyprland_missing() -> str:
    from orberad_tmux_launcher import hypr

    if not shutil.which("hyprctl"):
        return "hyprctl is not installed"
    if not hypr.hypr_env().get("HYPRLAND_INSTANCE_SIGNATURE"):
        return "no running Hyprland was found"
    return ""


def _find_window(target: Target) -> str | None:
    from orberad_tmux_launcher import hypr, places

    session = places.session_target(target.session, target.pane)
    rc, out = 1, ""
    if target.local:
        rc, out = places.run_tmux(target, ["list-clients", "-t", session, "-F", "#{client_tty}"])
        if rc == 0 and not out.split():
            return None  # detached here: a new client is wanted
    address = tracked_window(_key(target))
    if address:
        focus_log(f"{target.host} {target.session}: tracked window {address}")
    elif target.local and rc == 0:
        ttys = hypr.hypr_tty_map()
        address = next((ttys[t] for t in out.split() if t in ttys), None)
    elif not target.local:
        address = hypr.hypr_attach_window(places.destination(target.host), target)
        focus_log(f"{target.host} {target.session}: process match {address}")
    return address


def _hyprland_open(job: Job) -> bool:
    from orberad_tmux_launcher import hypr, places

    target = job.target
    address = _find_window(target)
    if not address:
        why: list[str] = []
        clients = hypr.hypr_clients(why)
        reason = f" ({why[0]})" if why else ""
        focus_log(f"{target.host} {target.session}: no window among {len(clients)}{reason}")
        return False
    focus_log(f"{target.host} {target.session}: window {address}")
    if target.window is not None:
        window = places.window_target(target.session, target.window, target.pane)
        places.run_tmux(target, ["select-window", "-t", window])
        if target.pane:
            places.run_tmux(target, ["select-pane", "-t", target.pane])
    return hypr.focus_address(address)


# ---- a new window ----------------------------------------------------------------------------


def clean_env() -> dict[str, str]:
    """The environment of a started terminal: nothing of the picker."""
    return {
        k: v
        for k, v in os.environ.items()
        if not k.startswith(("FZF_", "ORBERAD_TMUX_LAUNCHER_")) and k not in ("TMUX", "TMUX_PANE")
    }


def start(argv: Sequence[str], job: Job) -> bool:
    """Start a terminal of its own; False when it fails at once."""
    try:
        process = subprocess.Popen(
            list(argv),
            env=clean_env(),
            start_new_session=True,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    except (OSError, ValueError) as exc:
        focus_log(f"cannot start {argv[0]}: {exc}")
        return False
    try:
        if process.wait(START_S) != 0:
            focus_log(f"{argv[0]} ended at once with code {process.returncode}")
            return False
    except subprocess.TimeoutExpired:
        remember_window(_key(job.target), process.pid)
    return True


def _no_display() -> str:
    if not (os.environ.get("WAYLAND_DISPLAY") or os.environ.get("DISPLAY")):
        return "there is no display"
    return ""


def _kitty_missing() -> str:
    return "kitty is not installed" if not shutil.which("kitty") else _no_display()


def _kitty_open(job: Job) -> bool:
    argv = ["kitty", "-o", "confirm_os_window_close=0", f"--class={KITTY_CLASS}"]
    return start([*argv, f"--title={job.title}", *job.attach], job)


def _own_words() -> tuple[str, ...]:
    from orberad_tmux_launcher import settings

    return settings.registered().settings().open_command


def _command_missing() -> str:
    from orberad_tmux_launcher import settings

    words = _own_words()
    if not words:
        return "open_command is not set"
    if why := settings.bad_open_command(words):
        return why
    if not shutil.which(words[0]):
        return f"{words[0]} is not installed"
    return _no_display()


def fill(words: Sequence[str], job: Job) -> list[str]:
    """`{attach}` becomes the words of the attach command, `{title}` a harmless title."""
    title = re.sub(r"[^A-Za-z0-9 _.:/@+-]", "", job.title).lstrip("-")
    out: list[str] = []
    for word in words:
        out += job.attach if word == "{attach}" else [word.replace("{title}", title)]
    return out


def _command_open(job: Job) -> bool:
    return start(fill(_own_words(), job), job)


BUILTIN = (
    Opener("hyprland", "focus the window that shows it", _hyprland_missing, _hyprland_open),
    Opener("kitty", "a new kitty window", _kitty_missing, _kitty_open),
    Opener("command", "your open_command", _command_missing, _command_open),
)


# ---- showing ---------------------------------------------------------------------------------


def known() -> dict[str, Opener]:
    from orberad_tmux_launcher import settings

    booted = settings.registered().booted
    items = booted.points.items(POINT) if booted else BUILTIN
    return {item.id: item for item in items}


def attach_here(job: Job) -> int:
    sys.stdout.flush()
    try:
        os.execvpe(job.attach[0], list(job.attach), dict(os.environ))
    except OSError as exc:
        print(f"cannot run {job.attach[0]}: {exc}", file=sys.stderr)
    return 1


def open_first(job: Job, order: Sequence[str]) -> str:
    """The first opener of `order` that can show it does: "". Else why each could not."""
    tried = []
    openers = known()
    for name in order:
        opener = openers.get(name)
        if opener is None:
            continue
        try:
            why = opener.missing()
            if not why and opener.open(job):
                return ""
        except Exception as exc:  # an opener of another plugin may fail in any way
            why = str(exc)
        tried.append(f"{name} ({why or 'did not show it'})")
    return ", ".join(tried) or "none"


def show(job: Job, order: Sequence[str], *, here: bool) -> int:
    """An opener shows it; else this terminal attaches."""
    said = "none" if here else open_first(job, order)
    if not said:
        return 0
    if sys.stdin.isatty() and sys.stdout.isatty():
        return attach_here(job)
    print(f"there is no terminal to attach in; openers tried: {said}", file=sys.stderr)
    return 1


def title_of(target: Target, name: str = "") -> str:
    from orberad_tmux_launcher.ui.clean import cell

    return cell(f"{target.host}: {name or target.session or 'new session'}", 120)
