"""The picker with the real fzf, on a private tmux server."""

from __future__ import annotations

import contextlib
import http.client
import os
import time
from pathlib import Path

import pytest
from agentctl_core.kernel.errors import TmuxError
from agentctl_core.testing.tmux import wait_for
from agentctl_core.tmux.server import TmuxServer

import data


@pytest.fixture
def busy(world):
    world.agent("builds", "/perm Bash", "needs_permission")
    world.agent("deploy", "draw the release chart", "done")
    world.own.run("new-window", "-d", "-n", "logs", "sleep 600")
    return world


def test_open_search_and_quit(busy):
    busy.start()
    busy.see("vim> ")
    busy.see("logs")
    busy.keys("C-l")
    busy.see("vim/agents> ")
    busy.see("+ new agent")
    busy.keys("i")
    busy.see("agents> ")
    busy.type("deploy")
    busy.gone("+ new agent")
    busy.normal()
    busy.keys("q")
    busy.see("ENDED-0")


def test_typing_a_number_and_enter_attaches(busy):
    busy.start()
    busy.see("vim> ")
    busy.go_to("logs")
    busy.keys("Enter")
    busy.see("[actl-")  # the status line of the attached session


def test_mark_kill_group_fold_reply(busy):
    busy.start("--agents")
    busy.see("+ new agent")
    busy.go_to("draw the release")
    busy.keys("z")
    busy.see("○")
    assert busy.agents()["draw the release chart"]["state"] in ("done", "idle")
    busy.clear()
    busy.keys("M-g")
    busy.see("── Ungrouped ──")
    busy.keys("M-o")
    busy.see("hidden · enter unfolds")
    busy.keys("M-o")
    busy.gone("hidden · enter unfolds")
    busy.keys("M-g")
    busy.gone("── Ungrouped")
    busy.go_to("draw the release")
    busy.keys("C-s")
    busy.see("send to box1:")
    busy.type("start with tests")
    busy.keys("Enter")
    busy.see("enter to close")
    busy.keys("Enter")
    busy.see("vim/agents> ")
    busy.clear()
    busy.go_to("draw the release")
    busy.keys("x")
    busy.see("x again ends")
    busy.keys("x")
    busy.gone("draw the release chart ")
    busy.keys("q")
    busy.see("ENDED-0")


def test_alt_v_moves_an_agent_to_a_group(busy):
    assert busy.actl("group", "new", "Reports").returncode == 0
    busy.start("--agents")
    busy.see("+ new agent")
    busy.go_to("draw the release")
    busy.keys("M-v")
    busy.see("move 1 agent")
    busy.type("Reports")
    busy.gone("automatic")
    busy.keys("Enter")
    busy.see("moved 1")
    busy.keys("Enter")
    busy.see("vim/agents> ")
    busy.clear()
    busy.keys("M-g")
    busy.see("── Reports ──  ✓1")
    busy.see("── Ungrouped ──")


def test_what_the_person_chose_to_see_is_kept(busy):
    busy.start("--agents")
    busy.see("+ new agent")
    busy.keys("M-g")
    busy.see("── Ungrouped ──")
    busy.keys("q")
    busy.see("ENDED-0")
    busy.screen.run("kill-session", "-t", "=screen")
    busy.start("--agents")
    busy.see("── Ungrouped ──")


def test_a_hidden_preview_stays_hidden(busy):
    busy.start("--agents")
    busy.see("needs_permission ·")
    busy.keys("C-p")
    busy.gone("needs_permission ·")
    for key in ("j", "j", "k", "k"):
        busy.keys(key)
        time.sleep(0.3)
        assert " · " not in busy.shown(), "the first line of an agent's preview"
    busy.keys("?")
    busy.see("vim normal mode")
    busy.keys("j")
    busy.see(" · ")


def test_the_first_search_is_there_at_once(busy):
    busy.start("--query", "logs")
    busy.see("actl-")
    screen = busy.shown()
    assert ":logs" in screen and "fake:deploy" not in screen
    wait_for(lambda: ":logs" in busy.cursor())
    busy.keys("N")
    busy.see("which machine?")
    busy.keys("Escape")
    busy.see("vim> ")
    busy.see("logs")
    assert "fake:deploy" not in busy.shown()


def test_n_starts_a_session_on_the_rows_machine_and_attaches(busy):
    socket = busy.root.parent / f"tmux-{os.getuid()}" / "default"

    def names() -> set:
        if not socket.is_socket():
            return set()
        server = TmuxServer(socket, tmux_bin=busy.own.tmux_bin)
        return set(server.run("list-sessions", "-F", "#{session_name}").split())

    busy.start("--here")
    busy.see("builds")
    busy.keys("n")
    wait_for(names)
    (new,) = names()
    busy.see(f"[{new}]")


def listening_port(world) -> int:
    """The port of the fzf that runs under the screen's pane, read from its command line."""
    root = world.screen.run("display-message", "-p", "-t", "=screen:", "#{pane_pid}").strip()
    pending = [root]
    while pending:
        pid = pending.pop()
        proc = Path("/proc") / pid
        for word in (proc / "cmdline").read_bytes().decode(errors="replace").split("\0"):
            if word.startswith("--listen=127.0.0.1:"):
                return int(word.rsplit(":", 1)[1])
        pending += (proc / "task" / pid / "children").read_text().split()
    raise AssertionError("no fzf listens")


def test_another_user_cannot_drive_the_list(busy):
    busy.start()
    busy.see("vim> ")
    port = listening_port(busy)
    for headers in ({}, {"x-api-key": "guessed"}):
        connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        connection.request("POST", "/", body="execute(touch HIT)+abort", headers=headers)
        assert connection.getresponse().status == 401
        connection.close()
    busy.keys("C-l")
    busy.see("vim/agents> ")
    assert not list(busy.root.rglob("HIT"))


def test_hostile_names_and_titles_stay_text_on_the_screen(world):
    world.own.run("new-session", "-d", "-s", "plain", "sleep 600")
    for name in data.HOSTILE:
        with contextlib.suppress(TmuxError):  # tmux refuses some of them
            world.own.run("new-window", "-d", "-t", "=plain:", "-n", name, "sleep 600")
    cwd = world.root / "rack"
    cwd.mkdir()
    for prompt in data.HOSTILE[:4]:
        world.actl("new", "--kind", "fake", "-C", str(cwd), prompt, ACTL_AGENT="")
    world.start()
    world.see("plain")
    for keys in ((), ("C-l",), ("C-l",)):
        if keys:
            world.keys(*keys)
        world.see("vim")
        screen = world.shown(ansi=True)
        assert "\x1b]" not in screen, "no title or clipboard escape reaches the terminal"
    world.shot("hostile")
    for _ in data.HOSTILE:
        world.keys("j")
    world.keys("q")
    world.see("ENDED-0")
    assert not list(world.root.parent.rglob("HIT"))
