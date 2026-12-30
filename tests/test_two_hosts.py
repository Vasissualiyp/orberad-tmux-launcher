"""box1 and box2 of core's test harness: the other machine is read and driven through the
stand-in ssh."""

from __future__ import annotations

import json
import os
import shlex
import subprocess

import pytest
from orberad.testing import twohosts
from orberad.testing.tmux import wait_for

import data
from orberad_tmux_launcher import collect


@pytest.fixture
def two(tmp_path, real_tmux_bin, monkeypatch):
    monkeypatch.setenv("ORBERAD_TMUX_BIN", real_tmux_bin)
    # the far machine calls "tmux" by name; the tests' failing stub must not answer it
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "tmux").symlink_to(real_tmux_bin)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    made = twohosts.make(tmp_path / "two")
    for env in made.env.values():
        # the "default server" of both machines is an empty one, never the person's
        assert env["TMUX_TMPDIR"] == str(tmp_path)
    for home in made.homes.values():
        config = home / "orberad" / "config" / "config.toml"
        text = config.read_text()
        config.write_text(f"{text}\n[plugins]\npaths = [{json.dumps(str(data.REPO))}]\n")
    try:
        yield made
    finally:
        made.stop()


def listed(two, *words):
    done = two.orberad("tmux-launcher", "list", *words)
    assert done.returncode == 0, done.stderr
    return done.stdout


def test_sessions_and_agents_of_the_other_machine(two):
    started = two.orberad("new", "--kind", "fake", "--host", "box2", "-C", "~", "pack the files")
    assert started.returncode == 0, started.stderr
    wait_for(lambda: "pack the files" in listed(two, "--agents"), timeout=40)
    text = listed(two)
    assert "box2" in text and "orberad-" in text
    agents = two.json("tmux-launcher", "list", "--agents")["agents"]
    (mine,) = [a for a in agents if a["title"] == "pack the files"]
    assert mine["host"] == "box2" and mine["loc"]["pane"].startswith("%")
    wait_for(lambda: two.orberad("mark", mine["ref"], "done").returncode == 0, timeout=20)

    two.set_down("box2", True)
    down = listed(two)
    assert "Connection refused" in down
    conf_read = two.json("tmux-launcher", "list")["hosts"]
    assert [h["status"] for h in conf_read] == ["ok", "down"]
    two.set_down("box2", False)
    # core waits a moment before it asks a machine that did not answer again
    wait_for(lambda: all(h["up"] for h in two.json("ls")["hosts"]), timeout=40)
    ended = two.orberad("kill", mine["ref"], "--yes")
    assert ended.returncode == 0, ended.stderr


def test_a_machine_that_is_down_keeps_its_rows():
    old = data.host("box2", data.session("deploy", data.window(0, "notes", "%5")), read_at=5.0)
    new = data.host("box2", status="down", error="no route", read_at=9.0, sockets=[])
    kept = collect.keep_rows(old, new)
    assert (kept["status"], kept["read_at"], len(kept["sessions"])) == ("down", 5.0, 1)
    failed = {"asked_at": 9.0, "failed": True, "stale": True, "agents": [], "groups": []}
    kept = collect.keep_rows(data.fleet(), failed)
    assert kept["agents"] == data.agents() and kept["stale"] and "failed" not in kept
    up = data.host("box2")
    assert collect.keep_rows(old, up) is up


def test_attaching_there_uses_the_ssh_form(two):
    """`ssh -t -- box2 '<tmux words>'` is what the stand-in ssh of core accepts."""
    started = two.orberad("new", "--kind", "fake", "--host", "box2", "-C", "~", "check a job")
    assert started.returncode == 0, started.stderr
    wait_for(lambda: "check a job" in listed(two, "--agents"), timeout=40)
    (mine,) = two.json("tmux-launcher", "list", "--agents")["agents"]
    done = two.orberad("tmux-launcher", "attach", "box2", mine["loc"]["session"])
    assert "there is no terminal to attach in" in done.stderr, done.stderr
    argv = [two.env["box1"]["ORBERAD_SSH_BIN"], "-t", "--", "box2", shlex.join(["echo", "a b;"])]
    answer = subprocess.run(
        argv, env=two.env["box1"], capture_output=True, text=True, timeout=30, check=False
    )
    assert answer.stdout == "a b;\n", answer.stderr
