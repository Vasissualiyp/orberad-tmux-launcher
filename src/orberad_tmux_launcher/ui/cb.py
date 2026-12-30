"""What fzf runs at a key: `python -P -S cb.py RUN_DIR COMMAND ...`.

Only the standard library and this package's `ui` modules are loaded, so a key answers fast."""

from __future__ import annotations

import json
import os
import sys


def _prepare(run_dir: str) -> None:
    here = os.path.dirname(os.path.realpath(__file__))
    sys.path.insert(0, os.path.dirname(os.path.dirname(here)))
    try:  # an installed tree is read-only and would be compiled again at each key
        with open(os.path.join(run_dir, "run.json"), encoding="utf-8") as handle:
            sys.pycache_prefix = json.load(handle).get("pycache") or None
    except (OSError, ValueError, AttributeError):
        pass


def _rows(run, args):
    from orberad_tmux_launcher.ui import keys

    keys.cmd_filter(run)


def _refreshed(run, args):
    from orberad_tmux_launcher.ui import keys

    print(f"{keys.RELOAD}+{keys.header_action(run)}")


def _first_pos(run, args):
    from orberad_tmux_launcher.ui import keys

    keys.cmd_first_pos(run)


def _jump(run, args):
    from orberad_tmux_launcher.ui import keys

    keys.cmd_jump(run, args[0])


def _page(run, args):
    from orberad_tmux_launcher.ui import keys

    keys.cmd_mode(run, args[0])


def _toggle(run, args):
    from orberad_tmux_launcher.ui import keys

    keys.cmd_mode(run, f"toggle-{args[0]}")


def _fold(run, args):
    from orberad_tmux_launcher.ui import keys

    keys.cmd_group_fold(run, args[0] if args else "")


def _enter(run, args):
    row = run.row(args[0]) if args else None
    if not row:
        return
    if row["type"] == "group":
        _fold(run, args)
    else:
        print("accept")


def _vim(run, args):
    from orberad_tmux_launcher.ui import vim

    vim.cmd_vim(run, args[0], args[1] if len(args) > 1 else "")


def _keys(run, args):
    from orberad_tmux_launcher.ui import keys

    keys.cmd_keys(run)


def _preview(run, args):
    from orberad_tmux_launcher.ui import look

    look.preview(run, args[0] if args else "")


def _reply(run, args):
    from orberad_tmux_launcher.ui import reply

    reply.cmd_followup(run, args[0] if args else "")


def _bulk(run, args):
    from orberad_tmux_launcher.ui import reply

    reply.cmd_bulk(run, [a for a in args if a])


def _ask(run, args):
    from orberad_tmux_launcher.ui import reply

    reply.cmd_ask(run, args[0] if args else "")


def _move(run, args):
    from orberad_tmux_launcher.ui import move

    move.cmd_group_move(run, [a for a in args if a])


def _refetch(run, args):
    run.want_reading()


def _apply_mark(run, args):
    from orberad_tmux_launcher.ui import act

    act.cmd_mark_apply(run, args[0], args[1])


def _apply_kill(run, args):
    from orberad_tmux_launcher.ui import act

    act.cmd_kill_apply(run, args[0])


COMMANDS = {
    "rows": _rows,
    "refreshed": _refreshed,
    "first-pos": _first_pos,
    "jump": _jump,
    "page": _page,
    "toggle": _toggle,
    "fold": _fold,
    "enter": _enter,
    "vim": _vim,
    "keys": _keys,
    "preview": _preview,
    "reply": _reply,
    "bulk": _bulk,
    "move": _move,
    "ask": _ask,
    "refetch": _refetch,
    "apply-mark": _apply_mark,
    "apply-kill": _apply_kill,
}


def main(argv: list[str]) -> int:
    run_dir, command, args = argv[0], argv[1], argv[2:]
    _prepare(run_dir)
    from orberad_tmux_launcher.ui.rundir import Run

    try:
        COMMANDS[command](Run(run_dir), args)
    except (BrokenPipeError, KeyboardInterrupt):
        return 1
    return 0


if __name__ == "__main__":
    status = main(sys.argv[1:])
    try:
        sys.stdout.flush()
    except BrokenPipeError:  # fzf no longer reads: the cursor moved on
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
    sys.exit(status)
