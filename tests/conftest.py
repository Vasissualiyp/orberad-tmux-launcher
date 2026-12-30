"""Core's test isolation, a fresh core context for each test, and a filled run directory."""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

import data
from actl_tmux_launcher.ui import rundir

pytest_plugins = ["agentctl_core.testing.isolation"]

FAKES = data.REPO / "tests" / "fakes"
REAL_TMUX = shutil.which("tmux")  # found now: the tests put a refusing stub on PATH


@pytest.fixture(autouse=True)
def _own_context(isolated, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """Core's context otherwise stays from the test before. No real kitty or hyprctl, and no
    default tmux server of the person."""
    from agentctl_core.agents import records
    from agentctl_core.testing.agents import make_context

    # only these two: the stand-in fzf of the same directory is for the tests that ask for it
    stubs = tmp_path / "stubs"
    stubs.mkdir()
    for name in ("kitty", "hyprctl"):
        (stubs / name).symlink_to(FAKES / name)
    monkeypatch.setenv("PATH", f"{stubs}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("TMUX_TMPDIR", str(tmp_path))
    for name in ("DISPLAY", "WAYLAND_DISPLAY", "HYPRLAND_INSTANCE_SIGNATURE"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    restore = records.use(make_context(tmp_path))
    yield
    restore()
    # a test may have started a "default" server under its own directory: it goes with the test
    for socket in tmp_path.glob("**/tmux-*/*"):
        if REAL_TMUX and socket.is_socket():
            subprocess.run([REAL_TMUX, "-S", str(socket), "kill-server"], check=False,
                           capture_output=True)  # fmt: skip
    # a test that drops this would reach the person's own server with a plain "default"
    assert os.environ["TMUX_TMPDIR"] == str(tmp_path)


@pytest.fixture
def run_dir(tmp_path: Path) -> rundir.Run:
    run = rundir.Run(tmp_path / "run")
    (run.path / "hosts").mkdir(parents=True, mode=0o700)
    for position, item in enumerate(data.hosts()):
        run.write(f"hosts/{position}.json", item)
    run.write("fleet.json", data.fleet())
    run.write("run.json", {"actl": [sys.executable, "-c", "pass"], "tmux_bin": "tmux"})
    return run


@pytest.fixture
def home(isolated):
    """The test's ACTL_HOME, with this plugin loaded by path."""
    from agentctl_core.testing.plugins import home_with

    return home_with(data.REPO, isolated)


@pytest.fixture
def private_tmux(tmux_server):
    """A server under a private socket, gone after the test."""
    yield tmux_server


@pytest.fixture
def world(tmp_path, monkeypatch, isolated, tmux_server, real_tmux_bin):
    import world

    made = world.make(tmp_path, monkeypatch, isolated, tmux_server, real_tmux_bin)
    yield made
    made.own.kill_server()
