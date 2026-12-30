"""Openers with stand-ins for kitty and hyprctl."""

from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest
from orberad.testing.plugins import boot_with, make_tree

import data
from orberad_tmux_launcher import hypr, openers, settings

TARGET = openers.Target("box2", False, "/run/t/default", "deploy", window=0, pane="%5")
JOB = openers.Job(TARGET, "box2: deploy", ("ssh", "-t", "--", "box2", "tmux attach"))
ADDRESS = "0xabc1"


@pytest.fixture
def desk(isolated, tmp_path, monkeypatch):
    """A display, a Hyprland that answers, and a log of what the programs were told."""
    log, clients = tmp_path / "log", tmp_path / "clients.json"
    clients.write_text("[]")
    monkeypatch.setenv("FAKE_LOG", str(log))
    monkeypatch.setenv("FAKE_HYPR_CLIENTS", str(clients))
    monkeypatch.setenv("WAYLAND_DISPLAY", "wayland-test")
    monkeypatch.setenv("HYPRLAND_INSTANCE_SIGNATURE", "test")
    boot_with(data.REPO, home=isolated)

    class Desk:
        def told(self):
            return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []

        def windows(self, *found):
            clients.write_text(json.dumps(list(found)))

        def use(self, text):
            (isolated / "config" / "config.d" / "80-openers.toml").write_text(text)

    return Desk()


def booted_with(isolated, *trees):
    """Boot as a command does, so that the openers of the points are the known ones."""
    booted = boot_with([*trees, data.REPO] if trees else data.REPO, home=isolated)
    kept = sys.modules["orberad_tmux_launcher.settings"].registered()
    kept.booted = booted
    return booted


def kitty_calls(desk):
    return [words for words in desk.told() if words[0] == "kitty"]


def test_kitty_opens_one_window(desk, isolated):
    booted_with(isolated)
    assert openers.show(JOB, ("hyprland", "kitty"), here=False) == 0
    (words,) = kitty_calls(desk)
    assert words == [
        "kitty", "-o", "confirm_os_window_close=0", "--class=orberad-tmux-launcher",
        "--title=box2: deploy", *JOB.attach,
    ]  # fmt: skip


def test_hyprland_focuses_instead_of_opening(desk, isolated, monkeypatch):
    booted_with(isolated)
    helper = subprocess.Popen(
        [sys.executable, "-c", "import time; time.sleep(30)", "ssh", "-t", "box2",
         "tmux -u -S /run/t/default attach-session -t '=deploy:'"]
    )  # fmt: skip
    try:
        monkeypatch.setattr("orberad_tmux_launcher.places.destination", lambda host: "box2")
        monkeypatch.setattr("orberad_tmux_launcher.places.run_tmux", lambda *a: (0, ""))
        desk.windows({"address": ADDRESS, "pid": helper.pid, "at": [10, 20], "size": [100, 50]})
        assert openers.show(JOB, ("hyprland", "kitty"), here=False) == 0
    finally:
        helper.kill()
        helper.wait()
    assert kitty_calls(desk) == []
    told = [" ".join(w) for w in desk.told()]
    assert any(f"address:{ADDRESS}" in t for t in told)
    assert any("x = 60, y = 45" in t for t in told)
    log = (settings.cache_dir(settings.registered().paths) / "focus.log").read_text()
    assert f"window {ADDRESS}" in log


def test_a_session_of_the_same_name_on_another_server_is_another_window(desk, monkeypatch):
    commands = {
        1: "ssh -t box2 tmux -u -S /run/t/one attach-session -t '=deploy:'",
        2: "ssh -t box2 tmux attach -t deploy",
        3: "ssh -t box2 'tmux' -L two attach -t deploy",
        4: "ssh -t box2 tmux -u -S /run/t/one select-pane -t %5 ';' attach-session -t %5",
    }
    monkeypatch.setattr(hypr, "descendant_pids", lambda pid, depth=4: {pid})
    monkeypatch.setattr(hypr, "process_command", lambda pid: commands[pid])
    desk.windows(*({"address": f"0x{pid}", "pid": pid} for pid in commands))

    def shown(socket, session="deploy", host="box2"):
        target = openers.Target(host, False, socket, session, pane="%5")
        return hypr.hypr_attach_window(host, target)

    assert shown("/run/t/one") == "0x1"
    assert shown("/run/t/default") == "0x2"
    assert shown("/run/t/two") == "0x3"
    assert shown("/run/t/one", "$") == "0x4"
    assert shown("/run/t/three") is None
    assert shown("/run/t/one", "gard") is None and shown("/run/t/one", host="box") is None
    keys = {
        openers._key(openers.Target("box2", False, socket, session, pane=pane))
        for socket in ("/run/t/one", "/run/t/two")
        for session, pane in (("deploy", "%5"), ("deploy", "%6"), ("$", "%5"), ("$", "%6"))
    }
    assert len(keys) == 6


def test_old_hyprland_takes_the_dispatch_form(desk, monkeypatch):
    monkeypatch.setenv("FAKE_HYPR_EVAL", "1")
    assert hypr.hypr_focus(ADDRESS)
    assert desk.told()[-1] == ["hyprctl", "dispatch", "focuswindow", f"address:{ADDRESS}"]
    assert not hypr.hypr_focus("0x1; exit")


def test_the_live_instance_is_found(tmp_path, monkeypatch):
    for name, at in (("old", 1), ("new", 2)):
        socket = tmp_path / "hypr" / name / ".socket.sock"
        socket.parent.mkdir(parents=True)
        socket.write_text("")
        os.utime(socket, (at, at))
    monkeypatch.setenv("XDG_RUNTIME_DIR", str(tmp_path))
    assert hypr.hypr_env()["HYPRLAND_INSTANCE_SIGNATURE"] == "new"


def test_an_empty_list_says_why(desk, monkeypatch, tmp_path):
    monkeypatch.setenv("FAKE_HYPR_CLIENTS", str(tmp_path / "missing"))
    why: list[str] = []
    assert hypr.hypr_clients(why) == [] and "rc=1" in why[0]


def test_a_window_opened_before_is_found_by_its_pid(desk, isolated):
    booted_with(isolated)
    openers.remember_window(openers._key(TARGET), os.getpid())
    desk.windows({"address": ADDRESS, "pid": os.getpid()})
    assert openers.tracked_window(openers._key(TARGET)) == ADDRESS


def test_without_a_display_nothing_opens_and_the_message_names_why(
    desk, isolated, monkeypatch, capsys
):
    booted_with(isolated)
    monkeypatch.delenv("WAYLAND_DISPLAY")
    monkeypatch.delenv("HYPRLAND_INSTANCE_SIGNATURE")
    assert openers.show(JOB, ("hyprland", "kitty"), here=False) == 1
    said = capsys.readouterr().err
    assert "no running Hyprland" in said and "there is no display" in said
    assert desk.told() == []


def test_a_kitty_that_fails_at_once_is_not_counted(desk, isolated, monkeypatch, capsys):
    booted_with(isolated)
    monkeypatch.setenv("FAKE_KITTY_EXIT", "3")
    assert openers.show(JOB, ("kitty",), here=False) == 1
    assert "did not show it" in capsys.readouterr().err


def test_your_own_command(desk, isolated, tmp_path):
    program = data.REPO / "tests" / "fakes" / "kitty"
    desk.use(
        "[plugins.tmux-launcher]\n"
        f'open_command = ["{program}", "--title={{title}}", "-e", "{{attach}}"]\n'
    )
    booted_with(isolated)
    order = settings.registered().settings().openers
    assert order == ("hyprland", "command")
    job = openers.Job(TARGET, "-box2: $(x) deploy", JOB.attach)
    assert openers.show(job, order, here=False) == 0
    (words,) = kitty_calls(desk)
    assert words[1:] == ["--title=box2: x deploy", "-e", *JOB.attach]


def test_an_unknown_id_is_skipped(desk, isolated):
    desk.use('[plugins.tmux-launcher]\nopeners = ["nothing", "kitty"]\n')
    booted_with(isolated)
    order = settings.registered().settings().openers
    assert openers.show(JOB, order, here=False) == 0
    from orberad_tmux_launcher import doctor

    assert "no plugin adds the opener nothing" in doctor.check()["detail"]


def test_another_plugin_adds_an_opener(desk, isolated, tmp_path):
    body = (
        "class Plugin:\n"
        "    id = owner = 'zzz-desk'\n"
        "    optional = ('tmux-launcher',)\n\n"
        "    def register(self, api):\n"
        "        from orberad_tmux_launcher.openers import Opener\n"
        "        shown = lambda job: print(job.title) or True\n"
        "        item = Opener('desk', 'my desk', lambda: '', shown)\n"
        "        api.points.contribute('tmux-launcher.openers', item)\n"
    )
    tree = make_tree(tmp_path / "desk", "zzz-desk", body=body)
    manifest = tree / "plugin.toml"
    text = manifest.read_text()
    if "[optional]" in text:
        text = text.replace("[optional]\n", '[optional]\ntmux-launcher = ">=0.1"\n')
    else:
        text += '\n[optional]\ntmux-launcher = ">=0.1"\n'
    manifest.write_text(text)
    booted_with(isolated, tree)
    assert openers.show(JOB, ("desk",), here=False) == 0


def test_a_session_of_this_machine_is_found_by_its_terminal(desk, isolated, monkeypatch):
    booted_with(isolated)
    master, slave = os.openpty()
    helper = subprocess.Popen(["sleep", "30"], stdin=slave)
    target = openers.Target("box1", True, "/run/t/default", "builds", window=1, pane="%2")
    job = openers.Job(target, "box1: builds", ("tmux", "attach"))
    told, clients = [], [os.ttyname(slave)]

    def run_tmux(target, words):
        told.append(words[0])
        return 0, "\n".join(clients) if words[0] == "list-clients" else ""

    monkeypatch.setattr("orberad_tmux_launcher.places.run_tmux", run_tmux)
    desk.windows({"address": ADDRESS, "pid": helper.pid})
    try:
        assert openers.show(job, ("hyprland", "kitty"), here=False) == 0
        assert told == ["list-clients", "select-window", "select-pane"]
        assert kitty_calls(desk) == []
        clients.clear()  # nobody shows it: a new window
        assert openers.show(job, ("hyprland", "kitty"), here=False) == 0
        assert len(kitty_calls(desk)) == 1
    finally:
        helper.kill()
        helper.wait()
        os.close(master)
        os.close(slave)
