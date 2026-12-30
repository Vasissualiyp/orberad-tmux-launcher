"""The `orberad doctor` line: what of the optional programs and settings is usable."""

from __future__ import annotations

import shutil
import subprocess

from orberad_tmux_launcher import openers, settings

MIN_FZF = (0, 54, 0)


def fzf_version() -> str:
    """ "" when there is no fzf."""
    program = shutil.which("fzf")
    if not program:
        return ""
    try:
        out = subprocess.run(
            [program, "--version"], capture_output=True, text=True, timeout=5, check=False
        ).stdout
    except (OSError, subprocess.TimeoutExpired):
        return ""
    return out.split()[0][:20] if out.split() else ""


def fzf_usable(version: str) -> bool:
    parts = version.split("-", maxsplit=1)[0].split(".")
    if not all(p.isdigit() for p in parts):
        return False
    return tuple(int(p) for p in [*parts, "0", "0"][:3]) >= MIN_FZF


def check() -> dict:
    found = settings.registered().settings()
    version = fzf_version()
    said = [f"fzf {version or 'none'}", f"tmux {'found' if shutil.which('tmux') else 'none'}"]
    warnings = list(found.errors)
    if not fzf_usable(version):
        warnings.append("the picker needs fzf 0.54 or newer")
    if not shutil.which("tmux"):
        warnings.append("tmux is not installed on this machine")
    known = openers.known()
    usable = [n for n in found.openers if n in known and not known[n].missing()]
    said.append(f"openers: {', '.join(usable) or 'none, attaching in this terminal'}")
    warnings += [f"no plugin adds the opener {n}" for n in found.openers if n not in known]
    art = _art_problem(found)
    if art:
        warnings.append(art)
    detail = "; ".join([*said, *warnings])
    return {
        "status": "warn" if warnings else "ok",
        "detail": detail,
        "fix": "see the README of tmux-launcher" if warnings else "",
    }


def _art_problem(found) -> str:
    from orberad_tmux_launcher import art

    return art.load(art.path_of(settings.registered().paths, found.art_file))[1]
