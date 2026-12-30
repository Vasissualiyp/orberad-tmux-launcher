"""The private directory of one open picker: what was read, what the person chose to see, and
how the files are written so that no older answer wins."""

from __future__ import annotations

import contextlib
import fcntl
import json
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

from orberad_tmux_launcher.ui.base import token

ENV = "ORBERAD_TMUX_LAUNCHER_RUN"
MODE = {
    "page": "sessions",
    "attention": False,  # alt-a: only agents that need the person
    "all": False,  # alt-m: subagents and pane leftovers too
    "new": False,  # alt-l: only what changed since the agents page was last closed
    "by_group": False,  # alt-g
    "collapsed": {},
}


def write_text(path: Path, text: str) -> None:
    tmp = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", errors="replace") as handle:
        handle.write(text)
    os.replace(tmp, path)


def write_json(path: Path, data: dict) -> None:
    write_text(path, json.dumps(data))


def read_json(path: Path) -> dict:
    """{} when the file is missing or broken."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, RecursionError):
        return {}
    return data if isinstance(data, dict) else {}


class Run:
    def __init__(self, path: str | os.PathLike) -> None:
        self.path = Path(path)

    @classmethod
    def create(cls) -> Run:
        directory = os.environ.get("XDG_RUNTIME_DIR") or None
        if directory and not os.path.isdir(directory):
            directory = None
        run = cls(tempfile.mkdtemp(prefix="orberad-tmux-launcher-", dir=directory))
        (run.path / "hosts").mkdir(mode=0o700)
        return run

    def remove(self) -> None:
        shutil.rmtree(self.path, ignore_errors=True)

    def read(self, name: str) -> dict:
        return read_json(self.path / name)

    def write(self, name: str, data: dict) -> None:
        write_json(self.path / name, data)

    @contextlib.contextmanager
    def _locked(self, name: str):
        lock = self.path / f"{name}.lock"
        lock.parent.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(lock, os.O_RDWR | os.O_CREAT, 0o600)
        try:
            fcntl.flock(fd, fcntl.LOCK_EX)
            yield
        finally:
            os.close(fd)

    def update(self, name: str, change: Callable[[dict], None]) -> dict:
        with self._locked(name):
            data = self.read(name)
            change(data)
            self.write(name, data)
        return data

    def put(self, name: str, data: dict) -> bool:
        """Store a reading unless the file holds one that was asked for later."""
        with self._locked(name):
            if self.read(name).get("asked_at", 0) > data.get("asked_at", 0):
                return False
            self.write(name, data)
        return True

    def mode(self) -> dict:
        return {**MODE, **self.read("mode.json")}

    def set_mode(self, **changes: object) -> dict:
        return self.update("mode.json", lambda data: data.update(changes))

    def hosts(self) -> list[dict]:
        """The machines read so far, in inventory order."""
        found = []
        with contextlib.suppress(OSError):
            names = os.listdir(self.path / "hosts")
            numbers = sorted(int(n[:-5]) for n in names if n.endswith(".json") and n[:-5].isdigit())
            found = [self.read(f"hosts/{n}.json") for n in numbers]
        return [h for h in found if h.get("host")]

    def fleet(self) -> dict:
        data = self.read("fleet.json")
        return {"agents": [], "groups": [], **data}

    def row(self, wanted: str) -> dict | None:
        """What a token stands for in the current data."""
        return find_row(cached_state(self), wanted)

    def want_reading(self) -> None:
        """Ask the fetcher to read everything again now."""
        with contextlib.suppress(OSError):
            write_text(self.path / "wanted", "")


def opened() -> Run:
    """The run directory of the picker this process belongs to."""
    path = os.environ.get(ENV)
    if not path or not os.path.isfile(os.path.join(path, "run.json")):
        from orberad.kernel.errors import Refused

        raise Refused("bad_request", "this command is called by the open picker only")
    return Run(path)


def cached_state(run: Run) -> dict:
    """Everything a page is drawn from."""
    return {
        "hosts": run.hosts(),
        "fleet": run.fleet(),
        "mode": run.mode(),
        "run": run.read("run.json"),
    }


def window_token(host: str, socket: str, session: str, index: object) -> str:
    return token("w", host, socket, session, index)


def session_token(host: str, socket: str, session: str) -> str:
    return token("s", host, socket, session)


def idle_token() -> str:
    return token("i", "idle")


def new_agent_token() -> str:
    return token("n", "new-agent")


def _find_tmux(state: dict, wanted: str) -> dict | None:
    from orberad_tmux_launcher.ui.tree import adopt_proxied_sessions, idle_hosts

    hosts = adopt_proxied_sessions(state["hosts"])
    if wanted == idle_token():
        return {"type": "idle", "hosts": [h["host"] for h in idle_hosts(hosts)]}
    for host in hosts:
        name = host["host"]
        if wanted == token("h", name):
            return {"type": "host", "host": name, "data": host}
        for session in host.get("sessions", []):
            server = session.get("on", name)
            socket, key = session.get("socket", ""), session.get("key") or session["name"]
            base = {"host": server, "socket": socket, "session": session["name"]}
            base["by_pane"] = bool(session.get("key"))
            windows = session.get("windows", [])
            active = next((w for w in windows if w.get("active")), windows[0] if windows else {})
            if wanted == session_token(server, socket, key):
                return {**base, "type": "session", "window": None, "pane": active.get("pane", "")}
            for window in windows:
                if wanted == window_token(server, socket, key, window["index"]):
                    return {
                        **base,
                        "type": "window",
                        "window": window["index"],
                        "name": window["name"],
                        "pane": window.get("pane", ""),
                    }
    return None


def find_row(state: dict, wanted: str) -> dict | None:
    letter = wanted[:2]
    if letter == "a-":
        for agent in state["fleet"]["agents"]:
            if token("a", agent["ref"]) == wanted:
                return {"type": "agent", **agent}
    elif letter == "g-":
        groups = [*state["fleet"]["groups"], {"id": "ungrouped", "name": "Ungrouped"}]
        for group in groups:
            if token("g", group["id"]) == wanted:
                return {"type": "group", **group}
    elif letter == "n-":
        return {"type": "new-agent"} if wanted == new_agent_token() else None
    elif letter in ("w-", "s-", "h-", "i-"):
        return _find_tmux(state, wanted)
    return None


def patch_cached(run: Run, ref: str, change: Callable[[dict], None]) -> None:
    """Change one agent of the last reading at once. The reading now counts as newer than one
    that was under way, so that one cannot bring the old row back."""

    def apply(data: dict) -> None:
        for agent in data.get("agents", []):
            if agent.get("ref") == ref:
                change(agent)
        data["asked_at"] = time.time()

    run.update("fleet.json", apply)


# ---- what the person chose to see ------------------------------------------------------------


def current_mode(run: Run) -> str:
    return "agents" if run.mode()["page"] == "agents" else "sessions"


def last_look(state: dict) -> float:
    """When the agents page was last closed, 0 when never."""
    return float(state["mode"].get("looked") or state["run"].get("last_look") or 0)


# ---- talking to fzf --------------------------------------------------------------------------

CALLBACK = f'sh "${ENV}/c"'
PORT_ENV = "ORBERAD_TMUX_LAUNCHER_PORT"


def post_fzf(action: str) -> None:
    """Send an action to the listening fzf; nothing happens when there is none."""
    import http.client

    port, key = os.environ.get(PORT_ENV), os.environ.get("FZF_API_KEY", "")
    if not port or not port.isdigit():
        return
    connection = http.client.HTTPConnection("127.0.0.1", int(port), timeout=1)  # never a proxy
    try:
        connection.request("POST", "/", action.encode("utf-8", "replace"), {"x-api-key": key})
        connection.getresponse().read()
    except (OSError, http.client.HTTPException):
        pass  # fzf not listening yet (the next answer reloads) or already closed
    finally:
        connection.close()
