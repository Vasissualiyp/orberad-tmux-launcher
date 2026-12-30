"""The program that lists a machine, against real private tmux servers, and its parser."""

from __future__ import annotations

import os
import subprocess
from types import SimpleNamespace

import pytest
from agentctl_core.hosts.inventory import HostConf

import data
from actl_tmux_launcher import listing


def conf(**how) -> HostConf:
    return HostConf(name="box1", local=True, **how)


def test_parse_keeps_two_servers_apart():
    out = (
        "@socket /run/a\n%1:0:0:1:1:5:builds:logs\n%2:0:1:1:0:5:builds:logs\n"
        "@socket /run/b\n%1:0:0:1:1:5:builds:docs: with colons\n"
    )
    first, second = listing.parse(out)
    assert [s["windows"][0]["name"] for s in first.sessions + second.sessions] == [
        "logs",
        "docs: with colons",
    ]
    assert first.sessions[0]["windows"][0]["pane"] == "%1"


@pytest.mark.parametrize("text", data.HOSTILE)
def test_a_forged_name_changes_no_other_row(text):
    out = f"@socket /run/a\n%1:0:0:1:1:5:builds:{text}\n%2:1:0:0:1:5:builds:docs\n"
    (section,) = listing.parse(out)
    names = [w["name"] for s in section.sessions for w in s["windows"]]
    assert "docs" in names
    assert not any("\n" in n or "\x1b" in n for n in names)


def test_broken_lines_and_sockets_are_dropped():
    out = "%1:0:0:1:1:5:early:x\n@socket relative\n%1:0:0:1:1:5:a:b\n@socket /ok\nnonsense\n"
    (section,) = listing.parse(out)
    assert section.sessions == []


@pytest.mark.parametrize(
    "answer,status,said",
    [
        ((255, b"", b"** banner\nno route\n"), "down", "no route"),
        ((127, b"", b""), "no_tmux", ""),
        ((2, b"", b""), "down", "the listing failed with code 2"),
    ],
)
def test_what_another_machine_answers(monkeypatch, answer, status, said):
    from agentctl_core.hosts import transport

    called = SimpleNamespace(run=lambda *a, **k: answer)
    monkeypatch.setattr(transport, "get", lambda conf: called)
    found = listing.read_host(HostConf(name="box2"), ["-"], tmux_bin="tmux")
    assert (found["status"], found["error"]) == (status, said)


@pytest.mark.parametrize("how", [{"mode": "off"}, {"error": "bad entry"}, {"tmux": False}])
def test_a_machine_that_is_not_called(how):
    found = listing.read_host(conf(**how), ["-"], tmux_bin="/nonexistent")
    assert found["sessions"] == []


def test_no_tmux_and_no_server(tmp_path, real_tmux_bin):
    assert listing.read_host(conf(), ["-"], tmux_bin="/nonexistent")["status"] == "no_tmux"
    found = listing.read_host(conf(), ["-"], tmux_bin=real_tmux_bin)
    assert (found["status"], found["sessions"]) == ("ok", [])


def test_a_real_server(tmux_server, tmp_path):
    tmux_server.run("-f", "/dev/null", "new-session", "-d", "-s", "builds", "-n", "logs")
    tmux_server.run("new-window", "-d", "-t", "=builds:", "-n", "x; touch HIT", "sleep 30")
    sockets = [str(tmux_server.socket), str(tmux_server.socket)]
    found = listing.read_host(conf(), sockets, tmux_bin=tmux_server.tmux_bin)
    assert found["sockets"] == [str(tmux_server.socket)]
    (session,) = found["sessions"]
    assert [w["name"] for w in session["windows"]] == ["logs", "x; touch HIT"]
    assert session["windows"][0]["active"]


def test_the_program_is_constant():
    argv = listing.command("tmux", ["/run/$(touch HIT)"])
    assert argv[2] == listing.LIST_SH
    subprocess.run(argv, cwd="/tmp", env={"PATH": os.environ["PATH"]}, check=False,
                   capture_output=True)  # fmt: skip
    assert not os.path.exists("/tmp/HIT")


def test_sockets(tmp_path):
    from agentctl_core.kernel import config
    from agentctl_core.kernel.paths import Paths

    paths = Paths.from_env()
    record = SimpleNamespace(host="box2", tmux=SimpleNamespace(socket="/run/own"))
    far = HostConf(name="box2", tmux_socket="/run/set")
    found = listing.sockets_for(far, paths=paths, config=config.load(paths), records=[record])
    assert found == ["-", "/run/set", "/run/own"]
