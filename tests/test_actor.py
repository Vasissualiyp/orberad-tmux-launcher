"""Inside an agent the picker keeps no right of a person: core refuses what only a person may do,
also from the detached processes that have lost their parents."""

from __future__ import annotations

import shlex
import shutil

import pytest
from orberad.testing.tmux import wait_for

from orberad_tmux_launcher.ui import base, rundir
from world import ORBERAD


@pytest.fixture
def asking(world):
    world.agent("builds", "/perm Bash", "needs_permission")
    return world


def only(world) -> dict:
    (card,) = world.agents().values()
    return card


def as_variable(world):
    world.start("--agents", ORBERAD_AGENT="unknown")


def under_a_harness(world, session: str, inner: str) -> None:
    """A terminal whose shell core takes for a harness, with `inner` run under it."""
    harness = world.root / "claude"
    if not harness.exists():
        harness.symlink_to(shutil.which("sh"))
    command = shlex.join([str(harness), "-c", f"unset ORBERAD_AGENT; {inner}; sleep 600"])
    world.screen.run("-f", "/dev/null", "new-session", "-d", "-x", "160", "-y", "40",
                     "-s", session, command)  # fmt: skip
    world.screen.run("set-option", "-s", "escape-time", "10")


def as_child_of_a_harness(world):
    picker = shlex.join([*ORBERAD, "tmux-launcher", "--agents"])
    under_a_harness(world, "screen", f"{picker}; echo ENDED-$?")


@pytest.mark.parametrize("start", [as_variable, as_child_of_a_harness])
def test_kill_answer_and_bulk_are_refused(asking, start):
    world = asking
    state = only(world)["state"]
    start(world)
    world.see("+ new agent")
    world.go_to(only(world)["title"][:12])
    world.keys("x")
    world.see("x again ends")
    world.keys("x")
    world.see("kill failed:")
    world.shot(f"killed-{start.__name__}")
    wait_for(lambda: "builds" in world.cursor())  # the row came back
    world.keys("C-s")
    world.see("enter to close")
    assert "an agent cannot run `orberad answer`" in world.shown()
    world.keys("Enter")
    world.see("vim/agents> ")
    world.keys("B")
    world.see("answer (text, or 1/2/3")
    world.type("!")
    world.keys("Enter")
    world.see("1/2/3)>")
    world.type("1")
    world.keys("Enter")
    world.see("go? y/n>")
    world.type("y")
    world.keys("Enter")
    world.see("really answer")
    world.type("y")
    world.keys("Enter")
    world.see("enter to close")
    assert ": ok" not in world.shown()
    world.shot(f"refused-{start.__name__}")
    world.keys("Enter")
    world.see("vim/agents> ")
    assert only(world)["state"] == state, "nothing changed"


def test_a_callback_called_by_an_agent_is_not_the_person_of_the_open_picker(asking):
    """The person's picker is open. An agent runs the callbacks of x x itself: the process that
    kills is detached and has no agent among its parents any more."""
    world = asking
    card = only(world)
    world.start("--agents")
    world.see("+ new agent")
    (path,) = world.root.parent.glob("orberad-tmux-launcher-*")
    run = rundir.Run(path)
    call = f"sh {path}/c"
    ident = base.token("a", card["ref"])
    fleet = f"{path}/fleet.json"
    inner = (
        f"export {rundir.ENV}={path}; {call} vim x {ident}; {call} vim x {ident}; "
        f"until ! grep -q gone {fleet}; do sleep 0.1; done; echo BACK"
    )
    under_a_harness(world, "agent", inner)
    wait_for(lambda: "BACK" in world.screen.run("capture-pane", "-p", "-t", "=agent:"), timeout=20)
    assert "x again ends" in world.screen.run("capture-pane", "-p", "-t", "=agent:")
    assert only(world)["state"] == card["state"]
    assert "gone" not in run.fleet()["agents"][0]
