"""The commands: `orberad tmux-launcher`, `orberad tmux-agents`, `orberad rn`, `orberad
tmux-renamer`."""

from __future__ import annotations

import argparse
import json
import sys


def _picker_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--agents", action="store_true", help="start on the agents page")
    parser.add_argument("--here", action="store_true", help="attach in this terminal")
    parser.add_argument("--window", action="store_true", help="open the picker in a new window")
    parser.add_argument("--query", default="", metavar="TEXT", help="start with this search")


def _rename_options(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("host", nargs="?", help="the machine; this one without it")
    parser.add_argument("-n", "--dry-run", action="store_true", help="only print the plan")
    parser.add_argument("-y", "--yes", action="store_true", help="rename without asking")
    parser.add_argument("--no-model", action="store_true", help="send no pane text anywhere")


class Launcher:
    @staticmethod
    def configure(parser) -> None:
        _picker_options(parser)
        commands = parser.add_subparsers(dest="action", metavar="ACTION")
        one = commands.add_parser("list", help="print the page once as plain text")
        one.add_argument("--agents", action="store_true", default=argparse.SUPPRESS)
        one = commands.add_parser("attach", help="open one agent or one window")
        one.add_argument("--here", action="store_true", default=argparse.SUPPRESS)
        one.add_argument("words", nargs="+", metavar="REF | HOST SESSION [WINDOW]")
        _rename_options(commands.add_parser("rename", help="give numbered names a meaning"))
        one = commands.add_parser("art", help="print the drawing of a machine")
        one.add_argument("host", nargs="?")
        commands.add_parser("_fetch", help="called by the picker only")
        one = commands.add_parser("_preview", help="called by the picker only")
        one.add_argument("token")

    @staticmethod
    def run(args, out) -> int:
        action = getattr(args, "action", None)
        if action is None:
            return run_picker(args)
        return ACTIONS[action](args, out)


class Agents:
    configure = staticmethod(_picker_options)

    @staticmethod
    def run(args, out) -> int:
        args.agents = True
        return run_picker(args)


class Rename:
    configure = staticmethod(_rename_options)

    @staticmethod
    def run(args, out) -> int:
        return _rename(args, out)


def run_picker(args) -> int:
    from orberad_tmux_launcher import picker, window

    if args.window or not (sys.stdin.isatty() and sys.stdout.isatty()):
        return window.open_window(args)
    page = "agents" if args.agents else None
    return picker.run_picker(args.booted, page=page, here=args.here, query=args.query)


def _list(args, out) -> int:
    from orberad_tmux_launcher import collect
    from orberad_tmux_launcher.ui import clean, tree

    page = "agents" if args.agents else "sessions"
    state = collect.read_all(args.booted)
    state["mode"]["page"] = page
    if args.json:
        data = {"hosts": state["hosts"]} if page == "sessions" else state["fleet"]
        print(json.dumps(data, ensure_ascii=False), file=out)
        return 0
    for row in tree.tree(state, ""):
        number = f"{row.number:>3}" if row.number else "   "
        print(f"{number} {clean.plain(row.text)}".rstrip(), file=out)
    return 0


def _attach(args, out) -> int:
    from orberad_tmux_launcher import attach

    return attach.run(args.booted, args.words, here=args.here)


def _rename(args, out) -> int:
    from orberad.agents import rails
    from orberad.kernel.errors import Refused

    if not rails.cli_actor().human:
        raise Refused(
            "inside_agent",
            "rename changes a person's sessions; run it in a terminal of your own",
        )
    from orberad_tmux_launcher import rename

    return rename.cmd_rename(
        args.booted, args.host, dry_run=args.dry_run, yes=args.yes, use_model=not args.no_model
    )


def _art(args, out) -> int:
    from orberad.hosts import inventory

    from orberad_tmux_launcher import art, collect, settings
    from orberad_tmux_launcher.ui import clean

    kept = settings.registered()
    confs = inventory.hosts(args.booted.config)
    name = args.host or inventory.own()
    position = next((i for i, c in enumerate(confs) if c.name == name), None)
    if position is None:
        print(f"{clean.cell(name, 80)} is not a machine of this inventory", file=sys.stderr)
        return 1
    path = art.path_of(kept.paths, kept.settings().art_file)
    drawings, problem = art.load(path)
    text = art.drawing(drawings, name, collect.host_colour(confs[position], position))
    print(text if sys.stdout.isatty() else clean.plain(text), file=out)
    print(f"\nyour own drawing belongs in {path}, table [{name}]", file=out)
    if problem:
        print(problem, file=sys.stderr)
    return 0


def _fetch(args, out) -> int:
    from orberad_tmux_launcher import collect

    return collect.cmd_fetch(args.booted)


def _preview(args, out) -> int:
    from orberad_tmux_launcher import preview

    return preview.cmd_preview(args.token)


ACTIONS = {
    "list": _list,
    "attach": _attach,
    "rename": _rename,
    "art": _art,
    "_fetch": _fetch,
    "_preview": _preview,
}
