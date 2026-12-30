"""Vim normal mode.

fzf reads its query from the keyboard, so vim motion keys may only be active
outside the input line. Esc enters normal mode: the keys below are rebound
(they are unbound while in insert mode, so typing is unaffected) and i goes
back to insert mode. fzf exposes no viewport origin, so H/M/L use the known
page boundary while the list is clamped to its first/last page and otherwise
probe one offset at a time to learn the cursor's screen row; the probe
restores the view, so H/M/L never move it."""

from __future__ import annotations

import os
import time

from orberad_tmux_launcher.ui.rundir import CALLBACK, ENV, Run, current_mode, write_text

VIM_CHROME = 3  # prompt+info line, the header's separator rule and the header
DOUBLE_S = 0.6  # g g and z z: the second press within this time

NORMAL_KEYS = (
    [chr(c) for c in range(ord("a"), ord("z") + 1)]
    + [chr(c) for c in range(ord("A"), ord("Z") + 1)]
    + [str(d) for d in range(10)]
    + ["/", "?", "space", "ctrl-y", "ctrl-e", "ctrl-d", "ctrl-u", "ctrl-b", "ctrl-f"]
)
PROMPTS = {"sessions": "tmux> ", "agents": "agents> "}
NORMAL_PROMPTS = {"sessions": "vim> ", "agents": "vim/agents> "}
MARK_KEYS = {"d": "done", "z": "idle", "u": None}

# What n / N hand back to the picker through fzf's output (print, then accept).
NEW_SESSION = "new-session"
NEW_AGENT = "new-agent"
NEW_AGENT_ON = "new-agent-here"  # alt-n: the new-agent flow on the cursor row's machine

# fzf only exports the cursor's item (FZF_POS), not the first line of the
# viewport. Outside the first/last page one offset step moves the cursor one
# screen row, so probing one step at a time until FZF_POS changes reveals the
# row, and the same number of opposite offsets restores the view. This script
# is one step of that probe; cmd_vim writes its state and emits the first
# offset+transform. It is invoked as `sh <path>` so it need not be executable.
_AGAIN = f'transform:sh "${ENV}/vim-step.sh"'
VIM_STEP = (
    r"""#!/bin/sh
state=$(dirname "$0")/vim-probe
[ -f "$state" ] || exit 0
read -r mode p0 lines d < "$state"
d=$((d + 1))
if [ "$FZF_POS" != "$p0" ]; then
    mid=$(((lines - 1) / 2))
    if [ "$mode" = H ]; then
        tgt=$((p0 - lines + d)); back=offset-down
    elif [ "$mode" = M ]; then
        tgt=$((p0 - d + 1 + mid)); back=offset-up
    else
        tgt=$((p0 + lines - d)); back=offset-up
    fi
    acts=""
    i=0
    while [ "$i" -lt "$d" ]; do acts="$acts$back+"; i=$((i + 1)); done
    rm -f "$state"
    echo "${acts}pos($tgt)"
elif [ "$d" -ge "$lines" ]; then
    rm -f "$state"
    case "$mode" in
        H) echo "pos(1)" ;;
        M) echo "pos($((FZF_MATCH_COUNT - lines + 1 + (lines - 1) / 2)))" ;;
        *) echo "pos($FZF_MATCH_COUNT)" ;;
    esac
else
    printf '%s %s %s %s\n' "$mode" "$p0" "$lines" "$d" > "$state"
    if [ "$mode" = H ]; then echo 'offset-up+"""
    + _AGAIN
    + r"""'
    else echo 'offset-down+"""
    + _AGAIN
    + r"""'; fi
fi
"""
)


def vim_step_script(run: Run) -> None:
    """Write the probe script into the run directory."""
    write_text(run.path / "vim-step.sh", VIM_STEP)


def normal_mode(mode: str) -> str:
    """fzf actions entering vim normal mode: the picker opens in it and every page switch
    lands in it."""
    return f"rebind({','.join(NORMAL_KEYS)})+change-prompt({NORMAL_PROMPTS[mode]})"


def vim_bind_args(insert_prompt: str = "", mode_aware: bool = False) -> list[str]:
    """fzf --bind arguments for insert mode (default) plus a vim normal mode.
    mode_aware: the main picker, whose prompts follow the page; it opens in normal mode.
    Every binding is a constant string."""
    keys = ",".join(NORMAL_KEYS)
    vim = f"transform:{CALLBACK} vim"
    motions = {
        "j": "down",
        "k": "up",
        "G": "last",
        "0": "first",
        "H": f"{vim} H",
        "M": f"{vim} M",
        "L": f"{vim} L",
        "g": f"{vim} g",
        "z": f"{vim} z {{1}}" if mode_aware else f"{vim} z",
        "i": f"{vim} i" if mode_aware else f"unbind({keys})+change-prompt({insert_prompt})",
        "q": "abort",
        "ctrl-y": "offset-up",
        "ctrl-e": "offset-down",
        "ctrl-d": "half-page-down",
        "ctrl-u": "half-page-up",
        "ctrl-b": "page-up",
        "ctrl-f": "page-down",
    }
    if mode_aware:
        motions |= {
            "d": f"{vim} d {{1}}",
            "u": f"{vim} u {{1}}",
            "x": f"{vim} x {{1}}",
            "/": f"{vim} i",
            "P": f"transform:{CALLBACK} page other",
            "p": f"transform:{CALLBACK} page other",
            "?": f"change-preview-window(nofollow)+preview({CALLBACK} keys)+rebind(focus)",
            "n": f"print({NEW_SESSION})+accept",
            "N": f"print({NEW_AGENT})+accept",
            "B": f"execute({CALLBACK} bulk {{+1}})+{f'reload({CALLBACK} rows)'}",
            "space": "toggle+down",
        }
    args = [] if mode_aware else ["--bind", f"start:unbind({keys})"]
    escape = f"{vim} esc" if mode_aware else f"rebind({keys})+change-prompt({insert_prompt})"
    args += ["--bind", f"esc:{escape}"]
    for key in NORMAL_KEYS:
        args += ["--bind", f"{key}:{motions.get(key, 'ignore')}"]
    return args


def _double(run: Run, key: str) -> None:
    """A double press: g g = first, z z = middle. The second press only counts while the
    cursor has not moved in between."""
    state = run.path / "vim-prefix"
    pos = os.environ.get("FZF_POS") or ""
    try:
        last_key, last_pos, at = state.read_text().split()
    except (OSError, ValueError):
        last_key, last_pos, at = "", "", "0"
    if (last_key, last_pos) == (key, pos) and time.time() - float(at) < DOUBLE_S:
        state.unlink(missing_ok=True)
        print("first" if key == "g" else "offset-middle")
    else:
        write_text(state, f"{key} {pos} {time.time()}")


def cmd_vim(run: Run, key: str, ident: str = "") -> None:
    """Actions for a normal-mode key, from fzf's exported state."""
    mode = current_mode(run)
    if mode == "agents" and (key in MARK_KEYS or key == "x"):
        from orberad_tmux_launcher.ui import act

        if key == "x":
            act.cmd_kill(run, ident)
        else:
            act.cmd_mark(run, key, ident)
        return
    if key in ("d", "u", "x"):
        return
    if key in ("i", "esc"):
        keys = ",".join(NORMAL_KEYS)
        if key == "i":
            print(f"unbind({keys})+change-prompt({PROMPTS[mode]})")
        else:
            print(normal_mode(mode))
        return
    if key in ("g", "z"):
        _double(run, key)
        return
    _screen_line(run, key)


def _screen_line(run: Run, key: str) -> None:
    """H / M / L."""
    lines = max(1, int(os.environ.get("FZF_LINES") or 24) - VIM_CHROME)
    total = int(os.environ.get("FZF_MATCH_COUNT") or 0)
    pos = int(os.environ.get("FZF_POS") or 1)
    if total <= 0:
        return
    mid = (lines - 1) // 2
    if total <= lines:  # the whole list fits on one page
        print(f"pos({ {'H': 1, 'L': total, 'M': 1 + (total - 1) // 2}[key] })")
        return
    if pos <= lines:  # first page
        print(f"pos({ {'H': 1, 'L': lines, 'M': 1 + mid}[key] })")
        return
    if pos > total - lines:  # last page
        page = total - lines + 1
        print(f"pos({ {'H': page, 'L': total, 'M': page + mid}[key] })")
        return
    # Deeper in the list there is room to scroll either way, so probe the
    # cursor's screen row one line at a time (VIM_STEP restores the view and
    # moves the cursor to the wanted line once it knows the row).
    vim_step_script(run)
    write_text(run.path / "vim-probe", f"{key} {pos} {lines} 0\n")
    first = "offset-up" if key == "H" else "offset-down"
    print(f"{first}+{_AGAIN}")
