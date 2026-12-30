"""Every command of cb.py as fzf runs it: a process of its own."""

from __future__ import annotations

import json
import os
import resource
import statistics
import subprocess
import sys
import time

import pytest
from orberad.testing.tmux import wait_for

import data
from orberad_tmux_launcher.ui import clean, rundir, tree, vim

CB = str(data.REPO / "src" / "orberad_tmux_launcher" / "ui" / "cb.py")


@pytest.fixture
def cb(run_dir, tmp_path):
    log = tmp_path / "orberad.log"
    fake = [sys.executable, str(data.REPO / "tests" / "fakes" / "orberad.py"), str(log)]
    run_dir.write("run.json", {"orberad": fake, "tmux_bin": "tmux", "assistant": True})

    def run(*args, env=None, stdin=""):
        done = subprocess.run(
            [sys.executable, "-P", "-S", CB, str(run_dir.path), *args],
            env={**os.environ, "FZF_COLUMNS": "200", "FZF_LINES": "40", **(env or {})},
            input=stdin,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
        assert done.returncode == 0, done.stderr
        return done.stdout

    run.log = lambda: [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    run.dir = run_dir
    return run


def token_of(run, text, page="agents"):
    run.set_mode(page=page)
    rows = tree.tree(rundir.cached_state(run), "")
    return next(r.token for r in rows if r.token and text in clean.plain(r.text))


def word_of(run, ref):
    return next(a["word"] for a in run.fleet()["agents"] if a["ref"] == ref)


def test_rows_and_refreshed(cb):
    out = cb("rows")
    assert all(line.count("\t") == 1 for line in out.splitlines())
    assert cb("rows", env={"FZF_QUERY": "notes"}).count("\n") < out.count("\n")
    assert cb("refreshed").startswith(
        'reload(sh "$ORBERAD_TMUX_LAUNCHER_RUN/c" rows)+change-header:'
    )


def test_page_and_toggles(cb):
    assert cb("toggle", "attention") == "", "means nothing on the sessions page"
    out = cb("page", "agents")
    assert "change-prompt(vim/agents> )" in out and out.rstrip().split("+")[-1].startswith(
        "change-header:agents:"
    )
    assert "(needs you)" in cb("toggle", "attention")
    cb("toggle", "attention")
    assert "change-prompt(vim> )" in cb("page", "other")
    assert cb.dir.mode()["looked"] > 0


def test_first_position_and_jumps(cb):
    cb.dir.set_mode(page="agents")
    assert cb("first-pos", env={"FZF_QUERY": "3", "FZF_POS": "1"}) == "pos(3)\n"
    assert cb("first-pos", env={"FZF_QUERY": "", "FZF_POS": "1"}) == ""


def test_tab_goes_from_machine_to_machine(cb):
    """The agents: 1 on box1, 2 on box2, 3 and 4 on box1."""
    cb.dir.set_mode(page="agents")
    assert cb("jump", "next", env={"FZF_POS": "1"}) == "pos(2)\n"
    assert cb("jump", "next", env={"FZF_POS": "2"}) == "pos(3)\n"
    assert cb("jump", "next", env={"FZF_POS": "3"}) == "pos(2)\n", "around the end"
    assert cb("jump", "prev", env={"FZF_POS": "4"}) == "pos(2)\n"
    cb.dir.set_mode(page="sessions")
    lines = [n for n, row in enumerate(cb("rows").splitlines(), 1) if row[:2] in ("h-", "i-")]
    first, second, third = lines
    assert cb("jump", "next", env={"FZF_POS": str(first + 1)}) == f"pos({second})\n"
    assert cb("jump", "prev", env={"FZF_POS": str(third)}) == f"pos({second})\n"
    assert cb("jump", "next", env={"FZF_POS": str(third)}) == f"pos({first})\n"


def test_enter_folds_a_header_and_accepts_the_rest(cb):
    cb.dir.set_mode(by_group=True)
    header = token_of(cb.dir, "── Builds")
    agent = token_of(cb.dir, "count the spare")
    assert cb("enter", agent) == "accept\n"
    assert cb("enter", header).startswith("reload(")
    assert cb("enter", "") == ""
    assert "hidden" in cb("rows")


def test_normal_mode_keys(cb):
    assert cb("vim", "i") == f"unbind({','.join(vim.NORMAL_KEYS)})+change-prompt(tmux> )\n"
    env = {"FZF_POS": "3"}
    assert cb("vim", "g", env=env) == ""
    assert cb("vim", "g", env=env) == "first\n"
    assert cb("vim", "z", env=env) == ""
    time.sleep(0.7)
    assert cb("vim", "z", env=env) == "", "too late for a double press"
    assert cb("vim", "z", env=env) == "offset-middle\n"
    screen = {"FZF_LINES": "13", "FZF_MATCH_COUNT": "100", "FZF_POS": "5"}
    assert cb("vim", "M", env=screen) == "pos(5)\n"
    deep = {**screen, "FZF_POS": "50"}
    assert cb("vim", "H", env=deep).startswith("offset-up+transform:")


def test_the_scroll_probe_restores_the_view(cb):
    cb("vim", "H", env={"FZF_LINES": "13", "FZF_MATCH_COUNT": "100", "FZF_POS": "50"})
    step = cb.dir.path / "vim-step.sh"
    env = {**os.environ, "FZF_POS": "49", "ORBERAD_TMUX_LAUNCHER_RUN": str(cb.dir.path)}
    out = subprocess.run(
        ["sh", str(step)], env=env, capture_output=True, text=True, check=True
    ).stdout
    assert out == "offset-down+pos(41)\n"


def test_keys_help(cb):
    assert "ask the assistant" in cb("keys") and "x x" in cb("keys")
    cb.dir.write("run.json", {"orberad": ["true"], "assistant": False})
    assert "ask the assistant" not in cb("keys")


def test_mark_changes_the_row_at_once_and_runs_orberad(cb):
    cb.dir.set_mode(page="agents")
    token = token_of(cb.dir, "count the spare")
    assert cb("vim", "d", token).startswith("reload(")
    assert word_of(cb.dir, "box1/fake-ddddd") == "done"
    wait_for(cb.log)
    assert cb.log()[0]["words"] == ["mark", "box1/fake-ddddd", "done"]
    wait_for((cb.dir.path / "wanted").exists)


def test_a_failed_mark_rolls_back(cb):
    token = token_of(cb.dir, "count the spare")
    cb("vim", "z", token, env={"ORBERAD_FAKE_FAIL": "mark"})
    wait_for((cb.dir.path / "wanted").exists)
    assert word_of(cb.dir, "box1/fake-ddddd") == "working"


def test_a_key_that_means_nothing_does_nothing(cb):
    token = token_of(cb.dir, "builds", page="sessions")
    assert cb("vim", "d", token) == "" and cb("vim", "x", token) == ""
    cb("reply", token)
    assert cb.log() == []


def test_x_twice_ends_an_agent(cb):
    cb.dir.set_mode(page="agents")
    token = token_of(cb.dir, "count the spare")
    other = token_of(cb.dir, "which notes")
    assert "x again ends ddddd" in cb("vim", "x", token)
    assert "x again" in cb("vim", "x", other), "another row only asks"
    assert "x again" in cb("vim", "x", token)
    cb.dir.write("kill.json", {"token": token, "at": time.time() - 10})
    assert "x again" in cb("vim", "x", token), "too late"
    assert cb.log() == []
    assert cb("vim", "x", token).startswith("reload(")
    assert "count the spare" not in cb("rows")
    wait_for(cb.log)
    assert cb.log()[0]["words"] == [
        "kill",
        "box1/fake-ddddd",
        "--yes",
        "--expect-since",
        "2030-03-17T12:00:00Z",
    ]


def test_a_failed_kill_brings_the_row_back(cb):
    cb.dir.set_mode(page="agents")
    token = token_of(cb.dir, "count the spare")
    env = {"ORBERAD_FAKE_FAIL": "kill"}
    cb("vim", "x", token, env=env)
    cb("vim", "x", token, env=env)
    wait_for((cb.dir.path / "wanted").exists)
    assert "count the spare" in cb("rows")


def test_reply_sends_on_stdin(cb):
    token = token_of(cb.dir, "draw the release")
    out = cb("reply", token, stdin="start with tests\n\n")
    assert "sent" in out
    call = cb.log()[0]
    assert call["words"][:2] == ["send", "box1/fake-ccccc"]
    assert call["stdin"] == "start with tests"
    assert "start with tests" not in call["words"]


def test_reply_to_a_prompt_runs_answer(cb):
    cb("reply", token_of(cb.dir, "open the rack"), stdin="\n")
    assert cb.log()[0]["words"] == ["answer", "box1/fake-aaaaa"]


def test_bulk_skips_prompts_until_told(cb):
    tokens = [token_of(cb.dir, t) for t in ("open the rack", "which notes", "draw the release")]
    out = cb("bulk", *tokens, stdin="1\ny\n\n", env={"FZF_SELECT_COUNT": "3"})
    assert "1 permission prompt SKIPPED (press ! to include them)" in out
    assert [c["words"][0] for c in cb.log()] == ["send", "send"]


def test_bulk_answers_prompts_after_a_second_yes(cb):
    tokens = [token_of(cb.dir, t) for t in ("open the rack", "draw the release")]
    cb("bulk", *tokens, stdin="!\n1\ny\nn\n\n", env={"FZF_SELECT_COUNT": "2"})
    assert cb.log() == []
    cb("bulk", *tokens, stdin="!\n1\ny\ny\n\n", env={"FZF_SELECT_COUNT": "2"})
    answer = cb.log()[-1]["words"]
    assert answer[:5] == ["answer", "box1/fake-aaaaa", "--choice", "1", "--label=Yes"]


def test_bulk_without_a_selection_takes_the_state_section(cb):
    token = token_of(cb.dir, "which notes")
    out = cb("bulk", token, stdin="\n", env={"FZF_SELECT_COUNT": "0"})
    assert out.startswith("2 agents:")


def test_ask(cb):
    cb("ask", token_of(cb.dir, "count the spare"))
    assert cb.log()[0]["words"] == ["ask", "--hold", "--agent", "box1/fake-ddddd"]


def test_move_to_a_group(cb, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fzf = bin_dir / "fzf"
    fzf.write_text('#!/bin/sh\ncat >/dev/null\nprintf "ctrl-r\\n@new\\t x\\n"\n')
    fzf.chmod(0o755)
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    token = token_of(cb.dir, "count the spare")
    cb("move", token, env=env, stdin="Reports\n\n")
    assert [c["words"] for c in cb.log()] == [
        ["group", "new", "Reports"],
        ["group", "set", "Reports", "--remember", "box1/fake-ddddd"],
    ]
    out = cb("move", token, env=env, stdin="-x\n\n")
    assert "must not start with -" in out


def test_moving_a_whole_group_back_to_automatic_or_not_at_all(cb, tmp_path):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    fzf = bin_dir / "fzf"
    env = {"PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    fzf.write_text("#!/bin/sh\ncat >/dev/null\nexit 130\n")
    fzf.chmod(0o755)
    cb.dir.set_mode(by_group=True)
    header = token_of(cb.dir, "── Deploy")
    assert cb("move", header, env=env) == "" and cb.log() == []
    assert "no agents selected" in cb("move", "a-000000000000", env=env, stdin="\n")
    fzf.write_text('#!/bin/sh\ncat >/dev/null\nprintf "\\n@auto\\t x\\n"\n')
    assert "moved 3" in cb("move", header, env=env, stdin="\n")
    (call,) = cb.log()
    assert call["words"][:3] == ["group", "set", "--auto"] and len(call["words"]) == 6
    assert cb("vim", "d", header) == "" and cb("vim", "x", header) == ""
    assert len(cb.log()) == 1, "a header is not an agent"


def test_preview_texts(cb):
    cb.dir.set_mode(by_group=True)
    assert "Builds (1 agents)" in cb("preview", token_of(cb.dir, "── Builds"))
    assert "New agent" in cb("preview", token_of(cb.dir, "+ new agent"))
    assert cb("preview", "") == ""


def test_refetch(cb):
    cb("refetch")
    assert (cb.dir.path / "wanted").exists()


def test_no_callback_imports_core(cb):
    code = (
        "import runpy, sys\n"
        "sys.argv = [sys.argv[1], *sys.argv[2:]]\n"
        "try:\n    runpy.run_path(sys.argv[0], run_name='__main__')\n"
        "except SystemExit:\n    pass\n"
        "bad = [m for m in sys.modules if m.split('.')[0] == 'orberad']\n"
        "assert not bad, bad\n"
    )
    cb.dir.set_mode(page="agents")
    token = token_of(cb.dir, "count the spare")
    every = [["rows"], ["refreshed"], ["first-pos"], ["jump", "next"], ["page", "agents"],
             ["toggle", "all"], ["fold", "all"], ["enter", token], ["vim", "H", token],
             ["vim", "d", token], ["keys"], ["preview", "n-000000000000"], ["reply", ""],
             ["bulk", ""], ["move", ""], ["ask", ""], ["refetch"]]  # fmt: skip
    for args in every:
        done = subprocess.run(
            [sys.executable, "-P", "-S", "-c", code, CB, str(cb.dir.path), *args],
            input="\n",
            capture_output=True,
            text=True,
            env={**os.environ, "PATH": "/nonexistent"} if args == ["move", ""] else None,
            timeout=30,
            check=False,
        )
        assert done.returncode == 0, (args, done.stderr)


# about what the program does, in a fresh interpreter like it: JSON in, a pass over the text
REFERENCE = """
import json, subprocess, unicodedata
rows = [{"n": str(i), "t": "task " * 9} for i in range(700)]
for _ in range(10):
    [unicodedata.category(c) for row in json.loads(json.dumps(rows)) for c in row["t"][:9]]
"""


def _reference():
    subprocess.run([sys.executable, "-P", "-S", "-c", REFERENCE], check=True)


def _child_cost(run) -> tuple[float, float]:
    """User and system CPU seconds of the children that `run` waits for, and its wall seconds."""
    before, started = resource.getrusage(resource.RUSAGE_CHILDREN), time.monotonic()
    run()
    after, wall = resource.getrusage(resource.RUSAGE_CHILDREN), time.monotonic() - started
    return after.ru_utime + after.ru_stime - before.ru_utime - before.ru_stime, wall


def test_rows_answer_in_time(cb):
    """500 windows and 200 agents, against a reference process of the same kind run in turn with
    it: neither the load nor the machine's speed moves the ratio of the CPU times. Waiting (for a
    lock, a process) takes no CPU: the quickest of the 15 runs shows it."""
    sessions = [
        data.session(f"s{n}", *(data.window(i, f"w{i}", f"%{n * 5 + i}") for i in range(5)))
        for n in range(100)
    ]
    cb.dir.write("hosts/0.json", data.host("box1", *sessions))
    many = [
        data.agent(
            f"box1/fake-{n:05d}",
            f"task number {n}",
            "working",
            loc=data.loc(f"s{n % 100}", 0, "%1"),
        )
        for n in range(200)
    ]
    cb.dir.write("fleet.json", {**data.fleet(), "agents": many})
    ours, reference = [], []
    for _ in range(15):
        ours.append(_child_cost(lambda: cb("rows")))
        reference.append(_child_cost(_reference))
    ratio = statistics.median(a[0] / b[0] for a, b in zip(ours, reference, strict=True))
    quickest = min(wall for _, wall in ours) / min(wall for _, wall in reference)
    print(f"rows: {ratio:.2f} times the reference; the quickest run {quickest:.2f} times")
    # about 2 as written; a program that needs half as much CPU again is over the limit
    assert ratio <= 3.0
    assert quickest <= 5.0  # less exact under load, so a wider limit
