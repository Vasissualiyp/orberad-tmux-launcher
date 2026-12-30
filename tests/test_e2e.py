"""The whole picker as a person uses it: two machines, fake agents, the real fzf, a wide and a
narrow terminal. With ORBERAD_SHOTS set the screens are saved there."""

from __future__ import annotations

import json
import os
import shlex
import shutil

import pytest
from orberad.testing import twohosts
from orberad.testing.tmux import wait_for

import data
from world import ORBERAD, World

pytestmark = pytest.mark.e2e


class Desk(World):
    """A screen on a private tmux server, running as box1 of the two machines."""

    def __init__(self, two, screen) -> None:
        self.two, self.screen, self.root = two, screen, two.root

    def start(self, *args: str, columns: int = 140, lines: int = 40, **env: str) -> None:
        script = self.two.root / "picker.sh"
        exports = [f"export {k}={shlex.quote(v)}" for k, v in self.two.env["box1"].items()
                   if k.isidentifier()]  # fmt: skip
        command = shlex.join([*ORBERAD, "tmux-launcher", *args])
        script.write_text("\n".join([*exports, "unset ORBERAD_AGENT", command, "echo ENDED-$?",
                                     "sleep 600"]) + "\n")  # fmt: skip
        self.screen.run("-f", "/dev/null", "new-session", "-d", "-x", str(columns), "-y",
                        str(lines), "-s", "screen", f"sh {shlex.quote(str(script))}")  # fmt: skip
        self.screen.run("set-option", "-s", "escape-time", "10")

    def close(self) -> None:
        self.screen.run("kill-session", "-t", "=screen")

    def agents(self) -> dict[str, dict]:
        return {c["title"]: c for c in self.two.json("ls", "--all")["cards"]}

    def agent(self, host: str, name: str, prompt: str, state: str) -> None:
        directory = self.two.homes[host] / name
        directory.mkdir(exist_ok=True)
        done = self.two.orberad("new", "--kind", "fake", "--host", host, "-C", f"~/{name}", prompt)
        assert done.returncode == 0, done.stderr
        wait_for(lambda: self.state_of(name) == state, timeout=40)

    def state_of(self, directory: str) -> str:
        cards = self.agents().values()
        return next((c["state"] for c in cards if c["cwd"].endswith(f"/{directory}")), "")


@pytest.fixture
def desk(tmp_path, monkeypatch, tmux_server, real_tmux_bin):
    if not shutil.which("fzf"):
        pytest.skip("fzf is not installed: the picker is not tested")
    monkeypatch.setenv("ORBERAD_TMUX_BIN", real_tmux_bin)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "tmux").symlink_to(real_tmux_bin)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    two = twohosts.make(tmp_path / "two")
    for env in two.env.values():
        assert env["TMUX_TMPDIR"] == str(tmp_path)  # never the person's default server
    for home in two.homes.values():
        config = home / "orberad" / "config" / "config.toml"
        config.write_text(
            f'{config.read_text()}\n[agents]\ndefault_kind = "fake"\n'
            f"[plugins]\npaths = [{json.dumps(str(data.REPO))}]\n"
        )
    made = Desk(two, tmux_server)
    try:
        yield made
    finally:
        tmux_server.kill_server()
        two.stop()


def fill(desk) -> None:
    desk.agent("box1", "builds", "/perm Bash", "needs_permission")
    desk.agent("box1", "deploy", "draw the release chart", "done")
    desk.agent("box2", "rack", "pack the files", "done")


def test_a_wide_terminal_from_list_to_attach(desk):
    fill(desk)
    desk.start("--here")
    desk.see("vim> ")
    desk.see("box2", timeout=40)
    desk.see("orberad-rack", timeout=40)
    desk.see("window")  # the preview has arrived
    desk.shot("wide-sessions")
    desk.keys("C-l")
    desk.see("+ new agent")
    desk.see("pack the files", timeout=40)
    desk.see("needs_permission ·")  # the preview has arrived
    desk.shot("wide-agents")

    desk.go_to("pack the")
    desk.keys("C-s")
    desk.see("send to box2:")
    desk.type("water them too")
    desk.keys("Enter")
    desk.see("sent")
    desk.keys("Enter")
    desk.see("vim/agents> ")
    desk.clear()

    desk.go_to("builds")
    desk.keys("C-s")
    desk.see("option number:")
    desk.shot("wide-answer")
    desk.type("1")
    desk.keys("Enter")
    desk.see("enter to close")
    desk.keys("Enter")
    desk.see("vim/agents> ")
    wait_for(lambda: desk.state_of("builds") != "needs_permission", timeout=30)
    desk.clear()

    desk.go_to("draw the release")
    desk.keys("x")
    desk.see("x again ends")
    desk.keys("x")
    wait_for(lambda: desk.state_of("deploy") == "dead", timeout=30)
    desk.clear()

    reports = desk.two.homes["box1"] / "reports"
    reports.mkdir()
    desk.keys("N")
    desk.see("which machine?")
    desk.keys("Enter")
    desk.see("which kind?")
    desk.keys("Enter")
    desk.see("directory on box1")
    desk.type(str(reports))
    desk.keys("Enter")
    desk.see("tmux session on box1")
    desk.keys("Enter")
    desk.see("fake>", timeout=40)  # attached: the new agent's own pane
    desk.see("[orberad-")
    desk.shot("wide-attached")


def test_a_machine_goes_down_and_comes_back(desk):
    desk.agent("box2", "rack", "pack the files", "done")
    desk.start(lines=30, columns=140)
    desk.see("orberad-rack", timeout=40)
    desk.two.set_down("box2", True)
    desk.keys("C-r")
    screen = desk.see("rows from", timeout=40)
    assert "Connection refused" in screen and "orberad-rack" in screen, "its last rows stay"
    desk.shot("machine-down")
    desk.two.set_down("box2", False)
    desk.keys("C-r")
    desk.gone("rows from", timeout=60)
    desk.keys("q")
    desk.see("ENDED-0")


def test_a_narrow_terminal(desk):
    fill(desk)
    desk.start("--here", columns=70)
    desk.see("vim> ")
    desk.see("orberad-rack", timeout=40)
    desk.see("window")  # the preview has arrived
    desk.shot("narrow-sessions")
    desk.keys("C-l")
    desk.see("pack the files", timeout=40)
    desk.see("needs_permission ·")  # the preview has arrived
    desk.shot("narrow-agents")
    desk.keys("?")
    desk.see("vim normal mode")  # the help from its start, not scrolled to its end
    desk.shot("narrow-help")
    desk.keys("q")
    desk.see("ENDED-0")
    assert all(len(line) <= 70 for line in desk.shown().split("\n"))
