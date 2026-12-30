from __future__ import annotations

import json

from agentctl_core.kernel.paths import Paths

from actl_tmux_launcher import settings


def _load(web=None, text=""):
    paths = Paths.from_env()
    paths.ensure()
    paths.config_file.parent.mkdir(parents=True, exist_ok=True)
    paths.config_file.write_text(text)
    return settings.load(paths, web or {})


def test_defaults():
    found = _load()
    assert (found.start_page, found.refresh_s, found.preview, found.preview_turns) == (
        "sessions",
        20,
        "auto",
        6,
    )
    assert found.commands == ("tmux-agents", "rn", "tmux-renamer")
    assert found.openers == ("hyprland", "kitty")
    assert (found.open_command, found.art_file, dict(found.model), found.errors) == ((), "", {}, ())


def test_bad_values_give_the_default_and_a_line():
    web = {"start_page": "x", "refresh_s": 1, "preview": 3, "preview_turns": True}
    text = '[plugins.tmux-launcher]\nopeners = "kitty"\nart_file = 3\nmodel = "m"\n'
    found = _load(web, text + 'open_command = ["foot"]\n')
    assert (found.refresh_s, found.openers[0], found.art_file) == (20, "hyprland", "")
    assert len(found.errors) == 8


def test_own_command_changes_the_default_order():
    text = '[plugins.tmux-launcher]\nopen_command = ["foot", "{attach}"]\n'
    assert _load(text=text).openers == ("hyprland", "command")


def test_what_the_web_saved_cannot_name_a_program():
    paths = Paths.from_env()
    paths.ensure()
    web = {
        "open_command": ["sh", "-c", "true", "{attach}"],
        "openers": ["command"],
        "model": {"url": "http://192.0.2.7"},
        "art_file": "/srv/art.toml",
        "commands": [],
    }
    found = _load(web)
    assert found == _load()
    assert json.dumps(sorted(found.errors)) == "[]"
