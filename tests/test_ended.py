"""How a picker ends when nobody pressed q, and what more than one of them do to each other."""

from __future__ import annotations

import os
import shlex
import signal
import subprocess
import time
from pathlib import Path

import pytest
from orberad.testing.tmux import wait_for

import data
from orberad_tmux_launcher.ui import rundir
from world import ORBERAD


def runs(world) -> list[Path]:
    return list(world.root.parent.glob("orberad-tmux-launcher-*"))


def left(world) -> list[str]:
    """The processes that still carry the run directory of this test in their environment."""
    marker = f"{rundir.ENV}={world.root.parent}/".encode()
    found = []
    for proc in Path("/proc").iterdir():
        try:
            if proc.name.isdigit() and marker in (proc / "environ").read_bytes():
                found.append((proc / "cmdline").read_bytes().replace(b"\0", b" ").decode())
        except OSError:
            continue
    return found


def picker_pid(world) -> int:
    (run,) = runs(world)
    return rundir.Run(run).read("run.json")["pid"]


@pytest.fixture
def opened(world):
    world.own.run("-f", "/dev/null", "new-session", "-d", "-s", "builds", "sleep 600")
    world.start()
    world.see("builds")
    assert len(runs(world)) == 1 and left(world)
    return world


def test_a_closed_terminal_leaves_nothing(opened):
    opened.screen.run("kill-session", "-t", "=screen")
    wait_for(lambda: not left(opened) and not runs(opened), timeout=15)


def test_told_to_end_it_gives_the_terminal_back(opened):
    os.kill(picker_pid(opened), signal.SIGTERM)
    opened.see("ENDED-143")
    wait_for(lambda: not left(opened) and not runs(opened), timeout=15)
    assert "builds" not in opened.shown(), "fzf left its screen"


def test_killed_outright_the_fetcher_cleans_up(opened):
    os.kill(picker_pid(opened), signal.SIGKILL)
    wait_for(lambda: not left(opened) and not runs(opened), timeout=20)
    opened.gone("builds")


def test_a_tmux_that_ends_while_the_picker_is_open(opened):
    opened.own.kill_server()
    opened.keys("C-r")
    opened.gone("builds")
    opened.keys("q")
    opened.see("ENDED-0")


def test_two_pickers_do_not_share_a_directory(opened):
    command = shlex.join([*ORBERAD, "tmux-launcher", "--agents"]) + "; echo ENDED-$?; sleep 600"
    opened.screen.run("new-session", "-d", "-x", "160", "-y", "40", "-s", "other", command)
    wait_for(lambda: len(runs(opened)) == 2, timeout=20)
    for run in runs(opened):
        assert run.stat().st_mode & 0o777 == 0o700
        assert all(f.stat().st_mode & 0o077 == 0 for f in run.rglob("*") if f.is_file())
    opened.keys("C-l")
    opened.see("vim/agents> ")
    opened.keys("q")
    opened.see("ENDED-0")
    wait_for(lambda: len(runs(opened)) == 1)
    opened.screen.run("send-keys", "-t", "=other:", "q")
    wait_for(lambda: not runs(opened))


@pytest.mark.parametrize("words", [("_fetch",), ("_preview", "a-000000000000")])
def test_the_inner_commands_alone_say_what_they_are(world, words):
    done = world.orberad("tmux-launcher", *words)
    assert done.returncode != 0 and "Traceback" not in done.stderr
    assert "called by the open picker only" in done.stderr


def test_a_planted_link_is_not_written_through(tmp_path):
    victim, path = tmp_path / "victim", tmp_path / "last.json"
    victim.write_text("build")
    path.symlink_to(victim)
    path.with_name(f"last.json.{os.getpid()}.tmp").symlink_to(victim)
    rundir.write_text(path, "{}")
    assert victim.read_text() == "build"
    assert path.read_text() == "{}" and not path.is_symlink()


def test_the_cache_is_closed_to_others(world):
    cache = world.home / "cache" / "plugins" / "tmux-launcher"
    cache.mkdir(parents=True)
    cache.chmod(0o755)
    (cache / "focus.log").symlink_to(world.root / "victim")
    world.start()
    world.see("vim> ")
    wait_for((cache / "last" / "hosts.json").exists, timeout=20)
    for path in [cache, *cache.rglob("*")]:
        if not path.is_symlink() and "pyc" not in path.parts:
            assert path.stat().st_mode & 0o077 == 0, path


def test_a_slow_machine_does_not_hold_the_others(world):
    """box9 answers after a while: box1 and the keys do not wait for it."""
    slow = world.root / "ssh"
    slow.write_text("#!/bin/sh\nsleep 8\nexit 255\n")
    slow.chmod(0o755)
    world.config('[[hosts]]\nname = "box9"\nssh = "box9.example"\n', "40-host.toml")
    world.own.run("-f", "/dev/null", "new-session", "-d", "-s", "builds", "sleep 600")
    world.start(ORBERAD_SSH_BIN=str(slow))
    started = time.monotonic()
    world.see("builds")
    world.see("waiting: box9")
    assert time.monotonic() - started < 6
    world.keys("q")
    world.see("ENDED-0")
    mine = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, check=True)
    assert "_fetch" not in "".join(x for x in mine.stdout.splitlines() if str(data.REPO) in x)
