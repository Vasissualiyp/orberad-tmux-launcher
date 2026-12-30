"""`--window`, and a hotkey without a terminal: the picker in a terminal window of its own."""

from __future__ import annotations

import sys

from orberad_tmux_launcher import openers, settings


def open_window(args) -> int:
    from orberad.hosts import inventory
    from orberad.kernel import selfcmd

    words = [w for w, on in (("--agents", args.agents), ("--here", args.here)) if on]
    if args.query:
        words.append(f"--query={args.query}")
    target = openers.Target(inventory.own(), True, "", "")
    job = openers.Job(target, "tmux launcher", tuple(selfcmd.orberad_argv("tmux-launcher", *words)))
    order = settings.registered().settings().openers
    # hyprland only goes to what is open
    said = openers.open_first(job, [name for name in order if name != "hyprland"])
    if not said:
        return 0
    print(f"no terminal window could be opened; openers tried: {said}", file=sys.stderr)
    return 1
