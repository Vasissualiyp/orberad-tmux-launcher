"""The new-agent flow with given answers, and against core's `fake` harness."""

from __future__ import annotations

import os
import shlex
import shutil

import pytest
from agentctl_core.hosts.inventory import HostConf
from agentctl_core.model.lifecycle import Session, StartOptions

from actl_tmux_launcher import newagent

NOW = 1_900_000_000.0


def test_machines_that_can_start_an_agent_this_one_first():
    confs = [
        HostConf(name="box2"),
        HostConf(name="box1", local=True),
        HostConf(name="box3", tmux=False),
        HostConf(name="box4", mode="off"),
        HostConf(name="box5", interactive=False),
        HostConf(name="box6", mode="agentless"),
        HostConf(name="box7", error="bad entry"),
    ]
    rows = newagent.host_choices(confs, "box1")
    assert [r["label"] for r in rows] == ["box1 (this machine)", "box2"]


def test_resume_rows_mark_an_open_session():
    past = [
        Session(
            "fake", "box1", "s-logs", "/home/alice/demo-project", "sweep", "2030-03-17T12:00:00Z"
        ),
        Session("fake", "box1", "s-note", "/srv/deploy", "ship", ref="box1/fake-aaaaa"),
    ]
    rows = newagent.resume_rows(past, NOW)
    assert rows[0]["value"] is None
    assert "demo-project" in rows[1]["label"] and "open" not in rows[1]["label"]
    assert "● open" in rows[2]["label"]


def test_suggestions_and_plan():
    options = StartOptions(
        (),
        (),
        recent=({"path": "/home/alice/logs", "host": "box1"}, {"path": "/x", "host": "box2"}),
        projects=({"path": "/srv/deploy", "host": "box1", "name": "deploy"},),
    )
    past = [Session("fake", "box1", "s", "/home/alice/logs")]
    assert newagent.directory_suggestions(options, past, "box1") == ["~/logs", "/srv/deploy"]
    assert newagent.plan("fake", {"ref": "box1/x", "value": "s"}, None, None) == (
        "attach",
        "box1/x",
    )
    assert newagent.plan("fake", {"ref": None, "value": "s", "cwd": "/a"}, None, "builds") == (
        "new",
        {"kind": "fake", "tmux_session": "builds", "resume": "s", "cwd": "/a"},
    )
    assert newagent.tmux_rows(["builds"], "actl-logs")[1]["value"] == "builds"


def test_the_flow_starts_a_fake_agent(world):
    """The picker's N, with the real fzf and core's fake harness."""
    directory = world.root / "reports"
    directory.mkdir()
    world.config('[agents]\ndefault_kind = "fake"\n', "60-kind.toml")
    world.start()
    world.see("vim> ")
    world.keys("N")
    world.see("which machine?")
    world.keys("Enter")
    world.see("which kind?")
    world.keys("Enter")
    # the fake harness cannot resume, so there is no question about past sessions
    world.see("directory on box1")
    world.type(str(world.root / "nowhere"))
    world.keys("Enter")
    world.see("does not exist on box1")
    world.type(str(directory))
    world.keys("Enter")
    world.see("tmux session on box1")
    world.keys("Enter")
    world.see("fake>", timeout=40)
    assert any(c["cwd"] == str(directory) for c in world.agents().values())


def test_enter_as_soon_as_a_question_shows_picks_a_row(world):
    """fzf reads the rows while it draws: Enter on a header without rows cancels the question.
    This fzf gets the machines a second late."""
    real = shutil.which("fzf")
    slow = world.root / "slow"
    slow.mkdir()
    (slow / "fzf").write_text(
        "#!/bin/sh\n"
        'case "$*" in\n'
        f'  *"which machine?"*) (sleep 1; cat) | {shlex.quote(real)} "$@" ;;\n'
        f'  *) exec {shlex.quote(real)} "$@" ;;\n'
        "esac\n"
    )
    (slow / "fzf").chmod(0o755)
    world.start(PATH=f"{slow}{os.pathsep}{os.environ['PATH']}")
    world.see("vim> ")
    world.keys("N")
    world.see("which machine?")
    world.keys("Enter")
    world.see("which kind?")


def test_a_row_from_before_the_typing_is_not_the_answer(tmp_path, monkeypatch):
    """Enter can reach fzf before it has filtered the list: it then prints the typed path and the
    row that was highlighted before. This fzf prints given answers; it filters as the real one."""
    real, answer = shutil.which("fzf"), tmp_path / "answer"
    if not real:
        pytest.skip("fzf is not installed")
    fake = tmp_path / "fzf"
    fake.write_text(
        "#!/bin/sh\n"
        f'case "$*" in *--filter=*) exec {shlex.quote(real)} "$@" ;; esac\n'
        f"cat {shlex.quote(str(answer))}\n"
    )
    fake.chmod(0o755)
    monkeypatch.setenv("PATH", f"{tmp_path}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(newagent, "_has_fzf", lambda: True)

    def given(typed, row):
        answer.write_text(f"{typed}\n{row}\n")
        return newagent.ask_directory(["/srv/deploy"], "box1")

    assert given("/srv/nowhere", "~") == "/srv/nowhere"
    assert given("-x", "~") == "-x"
    assert given("depl", "/srv/deploy") == "/srv/deploy"
    assert given("", "/srv/deploy") == "/srv/deploy"
    assert given("", "") == "~"


def test_the_flow_with_given_answers(world):
    """Escape at any question starts nothing; the answers become the fields of the start."""
    asked: list[str] = []

    def answering(*picks):
        left = list(picks)

        def choose(title, labels, default=0):
            asked.append(title)
            pick = left.pop(0)
            return next(i for i, x in enumerate(labels) if x == pick) if pick else pick

        return choose

    where = str(world.root)
    assert newagent._ask("", answering(None), lambda *a: where) is None
    assert newagent._ask("box1", answering(None), lambda *a: where) is None
    assert newagent._ask("box1", answering("Fake agent"), lambda *a: None) is None
    assert newagent._ask("box1", answering("Fake agent", None), lambda *a: where) is None
    action, fields, host = newagent._ask("box1", answering("Fake agent", 0), lambda *a: where)
    assert (action, host) == ("new", "box1")
    assert fields == {"kind": "fake", "tmux_session": None, "cwd": where}
    assert asked[0] == "new agent: which machine?"
    assert world.agents() == {}


def test_the_person_reads_what_is_waited_for(world, monkeypatch, capsys):
    """A slow machine is named before each time it is asked, not after."""
    from agentctl_core.hosts import route

    shown, real = [], route.start_options

    def asked(host, **more):
        shown.append(capsys.readouterr().out)
        return real(host, **more)

    monkeypatch.setattr(route, "start_options", asked)
    picks = iter((0, 0, None))
    assert newagent._ask("", lambda *a: next(picks), lambda *a: str(world.root)) is None
    assert shown == ["reading box1...\n", "reading box1...\n"]


def test_a_failure_waits_to_be_read(isolated, monkeypatch, capsys):
    waited = []
    monkeypatch.setattr("builtins.input", lambda text="": waited.append(text) or "")
    assert newagent.run("box9") is None
    assert "box9" in capsys.readouterr().out and waited == ["press Enter to go back "]
