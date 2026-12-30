"""The attach command against a private tmux server: a client really attaches."""

from __future__ import annotations

import os
import shlex
from dataclasses import replace

import pytest
from agentctl_core.kernel.errors import TmuxError
from agentctl_core.testing.tmux import wait_for
from agentctl_core.tmux.server import TmuxServer

import data
from actl_tmux_launcher import follow, listing, openers, places
from actl_tmux_launcher.ui import rundir, tree

NAMES = [*(n for n in data.HOSTILE if "\x1b" not in n and "\t" not in n and "\n" not in n),
         "builds", "a b", "semi;"]  # fmt: skip


@pytest.fixture
def outer(tmux_socket, real_tmux_bin):
    """A second private server: its pane is the terminal the client attaches in."""
    server = TmuxServer(tmux_socket.with_name(f"o-{tmux_socket.name}"), tmux_bin=real_tmux_bin)
    yield server
    server.kill_server()


def sessions(server) -> list[str]:
    return server.run("list-sessions", "-F", "#{session_name}").splitlines()


def clients(server) -> list[str]:
    try:
        return server.run("list-clients", "-F", "#{session_name}").splitlines()
    except TmuxError:
        return []


def found(server) -> list[dict]:
    from agentctl_core.hosts.inventory import HostConf

    conf = HostConf(name="box1", local=True, tmux_socket=str(server.socket))
    return listing.read_host(conf, [str(server.socket)], tmux_bin=server.tmux_bin)["sessions"]


@pytest.mark.parametrize("name", NAMES)
def test_every_name_attaches_to_its_own_session(tmux_server, outer, name):
    tmux_server.run("-f", "/dev/null", "new-session", "-d", "-s", "decoy", "sleep 60")
    try:
        tmux_server.run("new-session", "-d", "-s", name, "sleep 60")
    except TmuxError:
        pytest.skip("tmux does not take this name")
    real = next((n for n in sessions(tmux_server) if n != "decoy"), "")
    item = next((s for s in found(tmux_server) if s["name"] != "decoy"), None)
    if not real or item is None:  # tmux reads "#(...)" in a new name as a format
        pytest.skip("tmux does not keep this name")
    window = item["windows"][0]
    target = openers.Target(
        "box1", True, str(tmux_server.socket), "$" if item.get("key") else item["name"],
        window=window["index"], pane=window["pane"],
    )  # fmt: skip
    argv = places.attach_argv(target, here=False, env={}, tmux_bin=tmux_server.tmux_bin)
    outer.run("-f", "/dev/null", "new-session", "-d", "-s", "o", shlex.join(argv))
    wait_for(lambda: clients(tmux_server))
    assert clients(tmux_server) == [real]


@pytest.mark.parametrize("name", ["$1", "bake\u200bry", "b" * 100])
def test_a_chosen_row_opens_its_own_session(isolated, tmux_server, outer, run_dir, name):
    """The rows of names that tmux reads as an id, that cleaning changed into the name of another
    session, or that were cut."""
    for other in ("builds", "b" * listing.NAME_MAX, name):
        tmux_server.run("-f", "/dev/null", "new-session", "-d", "-s", other, "sleep 60")
    real = sessions(tmux_server)
    if name not in real:
        pytest.skip("tmux does not keep this name")
    pane = tmux_server.run("list-panes", "-a", "-F", "#{pane_id}:#{session_name}").splitlines()
    pane = next(p.split(":")[0] for p in pane if p.split(":", 1)[1] == name)
    run_dir.write("hosts/0.json", data.host("box1", *found(tmux_server)))
    rows = [run_dir.row(r.token) for r in tree.tree(rundir.cached_state(run_dir), "") if r.token]
    mine = [r for r in rows if r.get("pane") == pane]
    assert [r["type"] for r in mine] == ["session", "window"]
    for number, row in enumerate(mine):
        target = follow._target("box1", row)
        argv = places.attach_argv(
            replace(target, local=True), here=False, env={}, tmux_bin=tmux_server.tmux_bin
        )
        outer.run("-f", "/dev/null", "new-session", "-d", "-s", f"o{number}", shlex.join(argv))
        wait_for(lambda n=number: len(clients(tmux_server)) == n + 1)
    assert clients(tmux_server) == [name, name]


def test_in_the_same_server_it_switches_and_in_another_it_nests(capsys):
    target = openers.Target("box1", True, "/run/t/one", "builds", window=1, pane="%2")
    env = {"TMUX": "/run/t/one,1,0"}
    argv = places.attach_argv(target, here=True, env=env, tmux_bin="tmux")
    assert argv[0] == "tmux" and argv[-3:] == ["switch-client", "-t", "=builds:"]
    assert capsys.readouterr().out == ""
    argv = places.attach_argv(target, here=True, env={"TMUX": "/run/t/two,1,0"}, tmux_bin="tmux")
    assert argv[:3] == ["env", "-u", "TMUX"] and "attach-session" in argv
    assert "prefix twice" in capsys.readouterr().out
    assert argv[argv.index("select-window") + 2] == "=builds:1"
    assert argv[argv.index("select-pane") + 2] == "%2"


def test_another_machine_through_ssh(isolated, monkeypatch):
    from agentctl_core.hosts.inventory import HostConf
    from agentctl_core.kernel.errors import Refused

    conf = HostConf(name="box2", ssh="box2")
    monkeypatch.setattr(places, "_conf", lambda host: conf)
    monkeypatch.delenv("ACTL_SSH_BIN", raising=False)
    target = openers.Target("box2", False, "/run/t/s", "a b;", window=0, pane="%1")
    argv = places.attach_argv(target, here=False, env={}, tmux_bin="tmux")
    assert argv[:6] == ["env", "TERM=xterm-256color", "ssh", "-t", "--", "box2"]
    words = shlex.split(argv[6])
    assert words[:4] == ["tmux", "-u", "-S", "/run/t/s"]
    assert words[-1] == "=a b;:" and ";" in words
    from agentctl_core.hosts import transport

    monkeypatch.setattr(transport, "get", lambda conf: object())
    far = HostConf(name="box3", transport="ssh-gateways")
    with pytest.raises(Refused, match="cannot open a terminal"):
        places.terminal_argv(far, ["tmux"])


def test_new_session_names_and_a_machine_without_tmux():
    from agentctl_core.hosts.inventory import HostConf

    assert places.new_session_name("2", {"2-0", "2-2"}) == "2-1"
    conf = HostConf(name="box3", ssh="box3", number="3", tmux=False)
    argv, name = places.proxied_session_command(conf, {"3-0"}, here=False, env={}, tmux_bin="tmux")
    assert name == "3-1" and argv[-4:-1] == ["new-session", "-s", "3-1"]
    assert "-t -- box3" in argv[-1] and argv[-1].endswith('exec "${SHELL:-/bin/sh}"')


def test_a_new_session_in_the_server_one_is_in_switches_to_it():
    from agentctl_core.hosts.inventory import HostConf

    usual = f"/run/t/tmux-{os.getuid()}/default"
    env = {"TMUX": f"{usual},1,0", "TMUX_TMPDIR": "/run/t"}
    here = {"here": True, "env": env, "tmux_bin": "tmux"}
    argv = places.new_session_argv(HostConf(name="box1", local=True), "", "1-0", **here)
    assert argv == ["tmux", "-u", "new-session", "-d", "-s", "1-0", ";",
                    "switch-client", "-t", "=1-0:"]  # fmt: skip
    argv, _ = places.proxied_session_command(
        HostConf(name="box3", ssh="box3", tmux=False), set(), **here
    )
    assert argv[-3:] == ["switch-client", "-t", "=box3-0:"]
    here["here"] = False
    argv = places.new_session_argv(HostConf(name="box1", local=True), "", "1-0", **here)
    assert argv == ["env", "-u", "TMUX", "tmux", "-u", "new-session", "-s", "1-0"]


def test_core_attach_gives_our_command(world):
    world.agent("deploy", "draw the release chart", "done")
    world.config('[attach]\nopener = "tmux-launcher"\n', "60-attach.toml")
    ref = world.agents()["draw the release chart"]["ref"]
    done = world.actl("attach", ref, "--print")
    assert done.returncode == 0, done.stderr
    assert "tmux-launcher attach" in done.stdout
    refused = world.actl("tmux-launcher", "attach", ref)
    assert refused.returncode == 1 and "no terminal to attach in" in refused.stderr


def test_attach_by_place_needs_a_real_one(world):
    world.own.run("-f", "/dev/null", "new-session", "-d", "-s", "builds", "sleep 60")
    done = world.actl("tmux-launcher", "attach", "box1", "builds", "7")
    assert done.returncode != 0 and "there is no builds:7" in done.stderr
    done = world.actl("tmux-launcher", "attach", "--here", "box1", "builds")
    assert "there is no terminal to attach in" in done.stderr
