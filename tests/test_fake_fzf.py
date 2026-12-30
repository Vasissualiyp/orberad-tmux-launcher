"""The picker with the stand-in fzf of tests/fakes: every binding runs as fzf would run it."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from orberad.testing.web import PERSON

import data


@pytest.fixture
def picker(world, tmp_path, real_tmux_bin):
    """`run(keys)`: the picker in this process's own terminal stand-in (a private tmux pane is
    not needed: stdin and stdout are a pseudo terminal)."""
    world.agent("deploy", "draw the release chart", "done")
    log = tmp_path / "fzf.log"

    def run(keys="", *args, **env):
        master, slave = os.openpty()
        import fcntl
        import struct
        import termios

        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 40, 160, 0, 0))
        environment = {
            **os.environ,
            "PATH": f"{data.REPO / 'tests' / 'fakes'}{os.pathsep}{os.environ['PATH']}",
            "FAKE_FZF_LOG": str(log),
            "FAKE_FZF_KEYS": keys,
            **env,
        }
        try:
            done = subprocess.run(
                [sys.executable, "-P", "-c", PERSON, "tmux-launcher", *args],
                stdin=slave, stdout=slave, stderr=subprocess.PIPE, env=environment,
                text=True, timeout=60, check=False,
            )  # fmt: skip
        finally:
            os.close(slave)
            os.close(master)
        return done

    run.events = lambda: [json.loads(x) for x in log.read_text().splitlines()]
    run.world = world
    return run


def test_without_fzf_the_message_names_the_list(picker, tmp_path):
    done = picker("", "--here", PATH=str(tmp_path / "empty"))
    assert done.returncode == 1
    assert (
        "the picker needs fzf 0.54 or newer (found: none). Without it: orberad tmux-launcher list"
        in done.stderr
    )


def test_an_old_fzf_is_named(picker):
    done = picker("", "--here", FAKE_FZF_VERSION="0.40.0 (old)")
    assert done.returncode == 1
    assert "the picker needs fzf 0.54 or newer (found: 0.40.0)" in done.stderr
    assert "orberad tmux-launcher list" in done.stderr


def test_every_binding_runs(picker):
    keys = (
        "ctrl-r tab btab type:char type: ctrl-l alt-a alt-a alt-m alt-l alt-l alt-g alt-o alt-o "
        "alt-g ctrl-h p p ? H M L g g z z i esc q"
    )
    done = picker(keys, "--here", FZF_DEFAULT_OPTS="--bind=q:ignore", FZF_DEFAULT_OPTS_FILE="/x")
    assert done.returncode == 0, done.stderr
    events = picker.events()
    start = next(e for e in events if "argv" in e)
    assert start["opts"] == "" and start["key"], "the person's own options are not used"
    ran = [e for e in events if "ran" in e]
    assert [e for e in ran if e["code"] != 0] == []
    assert any("change-header:agents" in e["out"] for e in ran)


def test_the_run_directory_and_the_fetcher_are_gone(picker, tmp_path):
    done = picker("q", "--here")
    assert done.returncode == 0, done.stderr
    assert list(tmp_path.glob("orberad-tmux-launcher-*")) == []
    mine = subprocess.run(["ps", "-eo", "args"], capture_output=True, text=True, check=True).stdout
    assert str(tmp_path) not in "\n".join(t for t in mine.splitlines() if "_fetch" in t)


def test_enter_on_the_new_agent_row_and_escape(picker):
    """The flow is cancelled at its first question: the list comes back."""
    done = picker("ctrl-l go:+\\snew\\sagent enter q", "--here")
    assert done.returncode == 0, done.stderr
    assert any("which machine?" in " ".join(e.get("argv", [])) for e in picker.events())


@pytest.mark.parametrize("name", data.HOSTILE[:6])
def test_a_hostile_session_name_runs_nothing(picker, name, tmp_path):
    world = picker.world
    world.own.run("new-session", "-d", "-s", "x", "-n", name.replace("\n", " "), "sleep 60")
    done = picker("ctrl-r type:x go:x q", "--here")
    assert done.returncode == 0, done.stderr
    assert not list(tmp_path.rglob("HIT"))
