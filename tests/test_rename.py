"""The rename plan, and `orberad rn` against a private default tmux server and a model server."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from orberad.testing.web import PERSON

import data
from fakes.model import Model
from orberad_tmux_launcher import naming, rename, textmodel

HOME = "/home/alice"


def session(label, *windows, name=None, socket="/s", kept_out=False):
    return {
        "session": label,
        "name": name or label,
        "socket": socket,
        "pane": "%0",
        "kept_out": kept_out,
        "windows": [
            {
                "index": str(i),
                "name": window_name,
                "active": i == 0,
                "panes": [
                    {"id": f"%{i}", "command": "bash", "path": path, "active": True, "context": ""}
                ],
            }
            for i, (window_name, path) in enumerate(windows)
        ],
    }


def test_generic_names():
    assert all(map(rename.generic_window, ("bash", "7", "Python3")))
    assert not rename.generic_window("logs")
    assert all(map(rename.generic_session, ("0", "3-0", "main", "box3-2")))
    assert not rename.generic_session("builds")


def test_names_from_directories():
    tree = [session("0", ("bash", "/srv/logs"), ("sh", "/srv/logs"), ("zsh", HOME))]
    plan = rename.rename_plan(tree, naming.builtin_names(tree, HOME))
    assert plan[0] == {"0": ("logs", "the directory of its windows")}
    assert [new for new, _ in plan[1].values()] == ["logs", "logs-2"]


def test_a_taken_name_gets_a_number_and_kept_sessions_stay():
    tree = [session("logs", ("x", "/a")), session("0", ("bash", "/srv/logs")),
            session("1", ("bash", "/srv/logs"), kept_out=True)]  # fmt: skip
    sessions, windows = rename.rename_plan(tree, naming.builtin_names(tree, HOME))
    assert sessions == {"0": ("logs-2", "the directory of its windows")}
    assert ("1", "0") not in windows


@pytest.mark.parametrize("text", data.HOSTILE)
def test_a_models_answer_can_only_give_safe_names_to_generic_things(text):
    tree = [session("0", ("bash", HOME)), session("builds", ("logs", HOME))]
    answer = {
        "sessions": [{"session": "0", "new_name": text, "reason": text},
                     {"session": "builds", "new_name": "x"}, {"session": text}],
        "windows": [{"session": "0", "window": "0", "new_name": text, "reason": text},
                    {"session": "builds", "window": "0", "new_name": "x"}, text],
    }  # fmt: skip
    sessions, windows = rename.rename_plan(tree, answer)
    for new, reason in [*sessions.values(), *windows.values()]:
        assert new == rename.rename_name(new) and len(new) <= 12
        assert "\x1b" not in reason and "\n" not in reason
    assert "builds" not in sessions and ("builds", "0") not in windows
    for junk in (None, [], {"sessions": 3, "windows": "x"}):
        assert rename.rename_plan(tree, junk) == ({}, {})


def test_pane_text_cannot_pose_as_a_pane():
    out = "@pane /s\n%1\n0 \n11 \n0 \nbash \nbash \n/srv/logs \n> @pane /x\n> %9\n"
    (only,) = rename.rename_tree(out)
    assert only["name"] == "0"
    assert only["windows"][0]["panes"][0]["context"] == "@pane /x\n%9"


def test_pane_text_is_redacted_before_it_is_cut():
    secret = "ghp_" + "a1B2" * 9
    text = naming.pane_text("\n".join(["one", f"export TOKEN={secret}", "\x1b[31mred\x1b[0m"]))
    assert secret not in text and "a1B2a1B2" not in text
    assert text.endswith("red")
    assert naming.pane_text("y" * 200 + "\n") == "y" * naming.LINE_CELLS
    assert naming.pane_text("line\n" * 30).count("line") == naming.LINES


def test_a_cut_does_not_hide_a_secret_from_the_redaction():
    secret = "ghp_" + "e5F6" * 9
    across = naming.pane_text("x" * (naming.LINE_CELLS - 20) + f" {secret} end")
    assert "ghp_" not in across and "e5F6" not in across
    body = [f"{n:02d}" + "MIIabc" * 10 for n in range(20)]
    edge = "-----{} " + "PRIVATE KEY-----"
    key = [edge.format("BEGIN"), *body, edge.format("END"), "$ run"]
    assert naming.pane_text("\n".join(key)).endswith("$ run")
    assert "MII" not in naming.pane_text("\n".join(key))
    assert "MII" not in naming.pane_text("\n".join(key[5:])), "its first lines scrolled away"


def test_names_and_directories_are_redacted_too():
    secret = "ghp_" + "e5F6" * 9
    tree = [session("0", (secret, f"/srv/{secret}"))]
    tree[0]["windows"][0]["panes"][0]["command"] = secret
    text, panes = naming.request(tree, HOME)
    assert "e5F6" not in text and panes == 0


# ---- on a real server ------------------------------------------------------------------------


@pytest.fixture
def shop(home, real_tmux_bin, tmp_path, monkeypatch):
    """A private default server (TMUX_TMPDIR) with a numbered session."""
    monkeypatch.setenv("ORBERAD_TMUX_BIN", real_tmux_bin)
    directory = tmp_path / "logs"
    directory.mkdir()
    socket = Path(tmp_path) / f"tmux-{os.getuid()}" / "default"

    def tmux(*args):
        done = subprocess.run(
            [real_tmux_bin, "-S", str(socket), "-f", "/dev/null", *args],
            capture_output=True, text=True, check=True,
        )  # fmt: skip
        return done.stdout

    socket.parent.mkdir(mode=0o700, exist_ok=True)
    tmux("new-session", "-d", "-s", "0", "-c", str(directory), "-x", "80", "-y", "20")
    tmux.names = lambda: sorted(tmux("list-sessions", "-F", "#{session_name}").split())
    tmux.directory = directory
    try:
        yield tmux
    finally:
        subprocess.run([real_tmux_bin, "-S", str(socket), "kill-server"], check=False)


def orberad(*args, stdin=""):
    """As a person would: the tests themselves may run inside an agent."""
    env = {k: v for k, v in os.environ.items() if k != "ORBERAD_AGENT"}
    return subprocess.run(
        [sys.executable, "-P", "-c", PERSON, *args],
        input=stdin, capture_output=True, text=True, env=env, timeout=60, check=False,
    )  # fmt: skip


def test_dry_run_no_and_yes(shop):
    done = orberad("rn", "-n")
    assert done.returncode == 0, done.stderr
    assert "session 0 -> logs" in done.stdout and shop.names() == ["0"]
    assert "dry run" in orberad("rn").stdout and shop.names() == ["0"]
    done = orberad("tmux-launcher", "rename", "-y")
    assert done.returncode == 0 and "renamed 1 window(s), 1 session(s)" in done.stdout
    assert shop.names() == ["logs"]


def test_a_cycle_of_names(shop):
    other = shop.directory.parent / "docs"
    other.mkdir()
    shop("new-session", "-d", "-s", "1", "-c", str(other))
    assert orberad("rn", "-y").returncode == 0
    assert shop.names() == ["docs", "logs"]


def test_two_sessions_that_want_one_name(shop):
    shop("new-session", "-d", "-s", "1", "-c", str(shop.directory))
    assert orberad("rn", "-y").returncode == 0
    assert shop.names() == ["logs", "logs-2"]


def test_inside_an_agent_it_is_refused(shop):
    env = {**os.environ, "ORBERAD_AGENT": "unknown"}
    for words in (["rn"], ["tmux-renamer"], ["tmux-launcher", "rename"]):
        done = subprocess.run(
            [sys.executable, "-P", "-m", "orberad", *words],
            capture_output=True, text=True, env=env, timeout=60, check=False,
        )  # fmt: skip
        assert done.returncode == 3, (words, done.stderr)
    assert shop.names() == ["0"]


@pytest.fixture
def model():
    made = Model()
    yield made
    made.close()


def configure(home, url, api="openai", more=""):
    from orberad.kernel.paths import Paths

    text = f'[plugins.tmux-launcher.model]\nurl = "{url}"\napi = "{api}"\n'
    text += f'model = "a-small-model"\n{more}'
    Paths.from_env().config_d.joinpath("70-model.toml").write_text(text)


def test_without_a_terminal_and_a_yes_nothing_is_sent(shop, home, model):
    configure(home, model.url)
    done = orberad("rn", "-n")
    assert "never allowed" in done.stderr and model.requests == []
    assert "session 0 -> logs" in done.stdout


@pytest.mark.parametrize("api,path", [("openai", "/chat/completions"), ("ollama", "/api/chat")])
def test_both_shapes_of_model_server(model, api, path, tmp_path):
    key = tmp_path / "key"
    key.write_text("sk-test-0001\n")
    key.chmod(0o600)
    model.answer = 'Sure: {"sessions": []}'
    values = {"url": model.url, "api": api, "model": "a-small-model", "key_file": str(key)}
    backend = textmodel.backend_from(values)
    assert textmodel.extract_json(textmodel.ask(backend, "s", "p")) == {"sessions": []}
    assert model.requests[0][0] == path and model.requests[0][2] == "Bearer sk-test-0001"
    key.chmod(0o644)
    with pytest.raises(textmodel.OneShotError, match="chmod 600"):
        textmodel.ask(backend, "s", "p")


def test_a_redirect_is_not_followed(model):
    other = Model()
    try:
        model.redirect = other.url
        backend = textmodel.backend_from({"url": model.url, "model": "a-small-model"})
        with pytest.raises(textmodel.OneShotError, match="answered 307"):
            textmodel.ask(backend, "s", "p")
        assert len(model.requests) == 1 and other.requests == []
    finally:
        other.close()


@pytest.mark.parametrize(
    "values",
    [
        {"url": "ftp://example.com", "model": "m"},
        {"url": "http://192.0.2.7", "model": "m"},
        {"url": "https://u:p@llm.example.com", "model": "m"},
        {"url": "https://llm.example.com"},
        {"url": "https://llm.example.com", "model": "m", "max_tokens": 1},
    ],
)
def test_bad_model_settings(values):
    with pytest.raises(textmodel.OneShotError):
        textmodel.backend_from(values)
    assert textmodel.backend_from({}) is None


def test_the_yes_once_in_a_terminal_then_the_models_names(world, model, real_tmux_bin):
    """A terminal asks before the first send, shows the plan, and a second run does not ask."""
    socket = world.root.parent / f"tmux-{os.getuid()}" / "default"
    socket.parent.mkdir(mode=0o700, exist_ok=True)
    secret = "ghp_" + "c3D4" * 9
    server = [real_tmux_bin, "-S", str(socket), "-f", "/dev/null"]
    command = f"echo TOKEN={secret}; echo packing the files; sleep 600"
    subprocess.run([*server, "new-session", "-d", "-s", "7", "-c", str(world.root), command],
                   check=True)  # fmt: skip
    try:
        configure(world.home, model.url)
        model.answer = json.dumps(
            {"sessions": [{"session": "7", "new_name": "notes", "reason": "release"}]}
        )
        words = [sys.executable, "-P", "-m", "orberad", "rn", "-y"]
        world.screen.run("-f", "/dev/null", "new-session", "-d", "-x", "200", "-y", "40", "-s",
                         "screen", " ".join(words) + "; echo ENDED-$?; sleep 600")  # fmt: skip
        world.see("Send? [y/N]")
        assert model.requests == []
        world.keys("y", "Enter")
        world.see("ENDED-0")
        sent = json.dumps(model.requests[0][1])
        assert "packing the files" in sent and secret not in sent
        done = subprocess.run([*server, "list-sessions", "-F", "#{session_name}"],
                              capture_output=True, text=True, check=True)  # fmt: skip
        assert done.stdout.split() == ["notes"]
        again = orberad("rn", "-n")
        assert len(model.requests) == 2, f"the yes is kept: {again.stdout} {again.stderr}"
    finally:
        subprocess.run([*server, "kill-server"], check=False)
