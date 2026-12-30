"""The settings of `[plugins.tmux-launcher]`.

Four harmless ones may also be saved from the web page. The others name programs, files or
addresses: they are read from the config files only, never from what the web saved."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

WORDS = ("tmux-agents", "rn", "tmux-renamer")
DEFAULT_OPENERS = ("hyprland", "kitty")
PAGES = ("sessions", "agents")
PREVIEWS = ("auto", "right", "down", "off")
SECTION = "plugins.tmux-launcher"


def _file_only(rule: dict[str, Any], title: str) -> dict[str, Any]:
    return {**rule, "title": title, "x-file-only": True}


_LIST = {"type": "array", "items": {"type": "string"}}

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "start_page": {
            "type": "string",
            "enum": list(PAGES),
            "default": "sessions",
            "title": "Page the picker opens",
        },
        "refresh_s": {
            "type": "integer",
            "minimum": 5,
            "maximum": 3600,
            "default": 20,
            "title": "Seconds between readings while the picker is open",
        },
        "preview": {
            "type": "string",
            "enum": list(PREVIEWS),
            "default": "auto",
            "title": "Place of the preview",
        },
        "preview_turns": {
            "type": "integer",
            "minimum": 1,
            "maximum": 40,
            "default": 6,
            "title": "Turns of a conversation in the preview",
        },
        "commands": _file_only({**_LIST, "default": list(WORDS)}, "Extra command words"),
        "openers": _file_only({**_LIST, "default": list(DEFAULT_OPENERS)}, "Openers, in order"),
        "open_command": _file_only({**_LIST, "default": []}, "Your own terminal command"),
        "art_file": _file_only({"type": "string", "default": ""}, "Your own drawings"),
        "model": _file_only({"type": "object"}, "Model that proposes names"),
    },
}


@dataclass(frozen=True)
class Settings:
    start_page: str = "sessions"
    refresh_s: int = 20
    preview: str = "auto"
    preview_turns: int = 6
    commands: tuple[str, ...] = WORDS
    openers: tuple[str, ...] = DEFAULT_OPENERS
    open_command: tuple[str, ...] = ()
    art_file: str = ""
    model: Mapping[str, Any] = field(default_factory=dict)
    errors: tuple[str, ...] = ()


def _strings(value: Any) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not all(isinstance(w, str) and "\0" not in w for w in value):
        return None
    return tuple(value)


def bad_open_command(words: tuple[str, ...]) -> str:
    """What is wrong with `open_command`, "" when nothing is."""
    if words.count("{attach}") != 1:
        return "one word of open_command must be exactly {attach}"
    if not words[0] or words[0] == "{attach}" or "{title}" in words[0]:
        return "open_command must start with a program"
    return ""


def words(section: Mapping[str, Any]) -> tuple[str, ...]:
    """Which of the short command words to add."""
    found = _strings(section.get("commands", list(WORDS)))
    return WORDS if found is None else tuple(w for w in WORDS if w in found)


def _web(values: Mapping[str, Any], errors: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, rule in SCHEMA["properties"].items():
        if rule.get("x-file-only"):
            continue
        value = values.get(name, rule["default"])
        if rule["type"] == "integer":
            good = type(value) is int and rule["minimum"] <= value <= rule["maximum"]
        else:
            good = value in rule["enum"]
        if not good:
            errors.append(f"{name} has a bad value, using {rule['default']!r}")
        out[name] = value if good else rule["default"]
    return out


def _files(section: Mapping[str, Any], errors: list[str]) -> dict[str, Any]:
    out: dict[str, Any] = {}
    for name, default in (
        ("commands", WORDS),
        ("openers", DEFAULT_OPENERS),
        ("open_command", ()),
    ):
        found = _strings(section.get(name, list(default)))
        if found is None:
            errors.append(f"{name} must be a list of strings")
            found = default
        out[name] = found
    out["commands"] = words(section)
    if out["open_command"] and (why := bad_open_command(out["open_command"])):
        errors.append(why)
    if out["open_command"] and "openers" not in section:
        out["openers"] = ("hyprland", "command")
    art = section.get("art_file", "")
    if not isinstance(art, str) or "\0" in art:
        errors.append("art_file must be a path")
        art = ""
    out["art_file"] = art
    model = section.get("model", {})
    if not isinstance(model, Mapping):
        errors.append("model must be a table")
        model = {}
    out["model"] = dict(model)
    return out


def load(paths: Any, web: Mapping[str, Any]) -> Settings:
    """`web`: the section as the plugin's API gives it (config overlaid with the web's saves)."""
    from agentctl_core.kernel import config

    errors: list[str] = []
    values = _web(web, errors)
    values.update(_files(config.load(paths).section(SECTION), errors))
    return Settings(**values, errors=tuple(errors))


@dataclass
class Registered:
    """What `register` keeps for the commands of this process."""

    paths: Any
    web: Mapping[str, Any]
    store: Callable[[str], Any]
    booted: Any = None

    def settings(self) -> Settings:
        return load(self.paths, self.web)


_registered: list[Registered] = []


def remember(entry: Registered) -> None:
    _registered[:] = [entry]


def registered() -> Registered:
    return _registered[0]


def cache_dir(paths: Any) -> Path:
    return paths.cache_dir / "plugins" / "tmux-launcher"


def private_dir(path: Path) -> Path:
    """The directory, for its owner only also when it was there before."""
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    if path.stat().st_mode & 0o077:
        path.chmod(0o700)
    return path
