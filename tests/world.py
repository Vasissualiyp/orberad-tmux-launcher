"""A small real world for the picker: an ORBERAD_HOME with the plugin, core's `fake` agents on the
program's own tmux server, and a private tmux server that holds the screen the picker runs on."""

from __future__ import annotations

import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest
from orberad.kernel.paths import Paths
from orberad.testing.plugins import home_with
from orberad.testing.tmux import wait_for
from orberad.tmux.server import TmuxServer, default_server

import data

ORBERAD = (sys.executable, "-P", "-m", "orberad")


class World:
    def __init__(self, home: Path, root: Path, screen: TmuxServer) -> None:
        self.home, self.root, self.screen = home, root, screen
        self.own = default_server(Paths.from_env(), {})

    def config(self, text: str, name: str = "50-test.toml") -> None:
        Paths.from_env().config_d.joinpath(name).write_text(text, encoding="utf-8")

    def orberad(self, *args: str, **env: str) -> subprocess.CompletedProcess:
        return subprocess.run(
            [*ORBERAD, *args],
            env={**os.environ, **env},
            cwd=self.root,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )

    def agents(self) -> dict[str, dict]:
        done = self.orberad("ls", "--json", "--all")
        assert done.returncode == 0, done.stderr
        found = json.loads(done.stdout)
        cards = found.get("agents") or found.get("cards") or []
        return {c["title"]: c for c in cards}

    def agent(self, directory: str, prompt: str, state: str) -> None:
        """Start a fake agent and wait until it is in `state`."""
        cwd = self.root / directory
        cwd.mkdir(exist_ok=True)
        done = self.orberad("new", "--kind", "fake", "-C", str(cwd), prompt, ORBERAD_AGENT="")
        assert done.returncode == 0, done.stderr
        wait_for(
            lambda: any(
                c["cwd"] == str(cwd) and c["state"] == state for c in self.agents().values()
            ),
            timeout=30,
        )

    def start(self, *args: str, columns: int = 160, lines: int = 40, **env: str) -> None:
        """`orberad tmux-launcher` on the screen, as a person would run it."""
        words = [*ORBERAD, "tmux-launcher", *args]
        exports = [f"{k}={shlex.quote(v)}" for k, v in env.items()]
        command = " ".join(["env", *exports, shlex.join(words)]) + "; echo ENDED-$?; sleep 600"
        self.screen.run("-f", "/dev/null", "new-session", "-d", "-x", str(columns), "-y",
                        str(lines), "-s", "screen", command)  # fmt: skip
        self.screen.run("set-option", "-s", "escape-time", "10")

    def shown(self, ansi: bool = False) -> str:
        words = ["capture-pane", "-p", "-t", "=screen:"]
        return self.screen.run(*words, *(["-e"] if ansi else []))

    def see(self, text: str, timeout: float = 20.0) -> str:
        try:
            wait_for(lambda: text in self.shown(), timeout=timeout)
        except Exception:
            raise AssertionError(f"never saw {text!r} on:\n{self.shown()}") from None
        return self.shown()

    def gone(self, text: str, timeout: float = 20.0) -> None:
        try:
            wait_for(lambda: text not in self.shown(), timeout=timeout)
        except Exception:
            raise AssertionError(f"{text!r} stayed on:\n{self.shown()}") from None

    def keys(self, *keys: str) -> None:
        self.screen.run("send-keys", "-t", "=screen:", *keys)

    def type(self, text: str) -> None:
        self.screen.run("send-keys", "-t", "=screen:", "-l", text)

    def cursor(self) -> str:
        """The line the cursor is on: fzf gives it a background colour."""
        for line in self.shown(ansi=True).splitlines():
            if re.search(r"\x1b\[48;5;\d+m▌", line):
                return re.sub(r"\x1b\[[0-9;:]*m", "", line)
        return ""

    def prompt(self) -> str:
        return self.shown().split("\n", 1)[0]

    def insert(self) -> None:
        """From normal mode to search mode, and wait until fzf is there."""
        self.keys("i")
        wait_for(lambda: not self.prompt().startswith("vim"), timeout=10)

    def normal(self) -> None:
        """Back to vim normal mode. A key sent right after esc would be read as alt-key."""
        self.keys("Escape")
        wait_for(lambda: self.prompt().startswith("vim"), timeout=10)

    def clear(self) -> None:
        """Empty the search."""
        self.insert()
        self.keys(*["BSpace"] * 40)
        self.normal()

    def go_to(self, text: str) -> None:
        """Search for a row and leave search mode, with the cursor on it."""
        self.insert()
        self.type(text)
        try:
            wait_for(lambda: text in self.cursor(), timeout=10)
        except Exception:
            raise AssertionError(f"the cursor is not on {text!r}:\n{self.shown()}") from None
        self.normal()

    def shot(self, name: str) -> None:
        """Save the screen when the environment names a directory for it."""
        target = data.SHOTS
        if target:
            Path(target, f"{name}.txt").write_text(self.shown(), encoding="utf-8")
            Path(target, f"{name}.ansi").write_text(self.shown(ansi=True), encoding="utf-8")


def make(tmp_path: Path, monkeypatch, home: Path, screen: TmuxServer, real_tmux: str):
    if not shutil.which("fzf"):
        pytest.skip("fzf is not installed: the picker is not tested")
    monkeypatch.setenv("ORBERAD_TMUX_BIN", real_tmux)
    monkeypatch.delenv("ORBERAD_AGENT", raising=False)
    root = tmp_path / "work"
    root.mkdir()
    home_with(data.REPO, home)
    world = World(home, root, screen)
    world.config("[harness.fake]\nwork_s = 0.05\n")
    return world
