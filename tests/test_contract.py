from __future__ import annotations

from agentctl_core.kernel.paths import Paths
from agentctl_core.testing.plugins import boot_with, contract, home_with, make_tree, report_of

import data

WORDS = {"tmux-launcher", "tmux-agents", "rn", "tmux-renamer"}


def _commands(booted) -> set[str]:
    return {c.name for c in booted.points.items("core.cli")} & WORDS


def _config(home, text: str) -> None:
    Paths.from_env({"ACTL_HOME": str(home)}).config_d.joinpath("20-words.toml").write_text(text)


def test_contract():
    assert contract(data.REPO) == []


def test_contributions(isolated):
    booted = boot_with(data.REPO, home=isolated)
    assert _commands(booted) == WORDS
    openers = [o.id for o in booted.points.items("tmux-launcher.openers")]
    assert openers == ["hyprland", "kitty", "command"]
    assert "tmux-launcher" in [o.id for o in booted.points.items("core.attach_openers")]


def test_words_can_be_dropped(isolated):
    home = home_with(data.REPO, isolated)
    _config(home, "[plugins.tmux-launcher]\ncommands = []\n")
    assert _commands(boot_with(data.REPO, home=home)) == {"tmux-launcher"}


def test_a_taken_word_is_reported_and_can_be_given_up(isolated, tmp_path):
    body = (
        "from agentctl_core.kernel.contrib import CliCommand\n\n"
        "class Plugin:\n"
        "    id = owner = 'aaa-other'\n\n"
        "    def register(self, api):\n"
        "        item = CliCommand('rn', 'another rn', 'actl_aaa_other.plugin:Plugin')\n"
        "        api.points.contribute('core.cli', item)\n"
    )
    other = make_tree(tmp_path / "other", "aaa-other", body=body)
    home = home_with([other, data.REPO], isolated)
    booted = boot_with([other, data.REPO], home=home)
    assert report_of(booted, "tmux-launcher").status != "ok"
    kept = '[plugins.tmux-launcher]\ncommands = ["tmux-agents"]\n'
    _config(home, kept)
    booted = boot_with([other, data.REPO], home=home)
    assert report_of(booted, "tmux-launcher").status == "ok"
