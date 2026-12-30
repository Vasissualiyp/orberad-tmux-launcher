"""`rn`: give numbered and generic tmux sessions and windows a name, after showing the plan."""

from __future__ import annotations

import os
import re
import sys

from actl_tmux_launcher import listing, naming, openers, places, settings
from actl_tmux_launcher.ui.clean import cell

# Names that say what program runs, not what the work is. Only these windows
# are candidates for renaming; descriptive names/tools/projects are kept.
GENERIC_WINDOWS = frozenset(
    (
        *("bash", "zsh", "sh", "fish", "shell", "tmux", "screen", "ssh", "claude", "opencode"),
        *("aider", "code", "codium", "cursor", "node", "python", "python3", "ipython", "exec"),
        "login",
    )
)
GENERIC_SESSIONS = frozenset({"main", "default", "tmp", "work", "shell"})

# One program for a machine: every field is one line of its own, and every line of pane text
# starts with "> ", so that nothing on a pane can pose as the next pane.
TREE_SH = r"""
t=$1; shift
command -v "$t" >/dev/null 2>&1 || exit 127
one() { "$t" -u -S "$s" display-message -p -t "$p" "$1" 2>/dev/null | tr '\n' ' '; echo; }
for s do
  [ "$s" = - ] && s="${TMUX_TMPDIR:-/tmp}/tmux-$(id -u)/default"
  [ -S "$s" ] || continue
  for p in $("$t" -u -S "$s" list-panes -a -F '#{pane_id}' 2>/dev/null); do
    printf '@pane %s\n%s\n' "$s" "$p"
    one '#{window_index}'
    one '#{window_active}#{pane_active}'
    one '#{session_name}'
    one '#{window_name}'
    one '#{pane_current_command}'
    one '#{pane_current_path}'
    "$t" -u -S "$s" capture-pane -pJ -t "$p" -S -100 2>/dev/null | sed 's/^/> /'
  done
done
exit 0
"""
PANE = re.compile(r"%\d+")
READ_S = 60  # the program asks for each pane alone


def generic_window(name: str) -> bool:
    return name.lower() in GENERIC_WINDOWS or re.fullmatch(r"\d+", name) is not None


def generic_session(name: str) -> bool:
    low = name.lower()
    return (
        low in GENERIC_SESSIONS
        or re.fullmatch(r"(?:[a-z][a-z0-9_]*|\d+)-\d+", low) is not None
        or re.fullmatch(r"\d+", low) is not None
    )


def _panes(out: str):
    """(socket, fields, lines of text) of each pane the program printed."""
    for block in ("\n" + out).split("\n@pane ")[1:]:
        lines = block.split("\n")
        if len(lines) < 8 or not PANE.fullmatch(lines[1]):
            continue
        text = "\n".join(t[2:] for t in lines[8:] if t.startswith("> "))
        yield lines[0], [f.removesuffix(" ") for f in lines[1:8]], text


def rename_tree(out: str, keep=None) -> list[dict]:
    """Sessions -> windows -> panes. `session` is the name a plan speaks of, which gets a
    number when two servers have the same name."""
    sessions: dict[tuple, dict] = {}
    labels: set[str] = set()
    for socket, (pane, index, flags, name, window_name, command, path), text in _panes(out):
        session = sessions.get((socket, name))
        if session is None:
            label, n = name, 2
            while label in labels:
                label, n = f"{name}#{n}", n + 1
            labels.add(label)
            session = sessions[(socket, name)] = {
                "session": label,
                "name": name,
                "socket": socket,
                "pane": pane,
                "kept_out": bool(keep) and not keep(name),
                "windows": {},
            }
        window = session["windows"].setdefault(
            index,
            {"index": index, "name": window_name, "active": flags[:1] == "1", "panes": []},
        )
        found = {"id": pane, "command": command, "path": path, "context": text}
        window["panes"].append({**found, "active": flags[1:2] == "1"})
    return [{**s, "windows": list(s["windows"].values())} for s in sessions.values()]


def rename_name(name: object) -> str:
    """A short tmux-safe name (letters, digits, _ + -)."""
    name = re.sub(r"\s+", "-", str(name or "").strip())
    name = re.sub(r"[^A-Za-z0-9_+\-]", "", name)
    return name.strip("-._")[:12].strip("-._")


def _wanted(tree: list[dict], answers: list[dict]) -> tuple[dict, dict]:
    """Valid proposals by session and by (session, window); a later answer wins."""
    known = {s["session"]: s for s in tree if not s["kept_out"]}
    windows = {(s["session"], w["index"]): w["name"] for s in known.values() for w in s["windows"]}
    sessions_wanted: dict = {}
    windows_wanted: dict = {}
    for answer in answers:
        raw = answer if isinstance(answer, dict) else {}
        for kind in ("sessions", "windows"):
            items = raw.get(kind)
            for item in items if isinstance(items, list) else []:
                if not isinstance(item, dict):
                    continue
                label = str(item.get("session", ""))
                new = rename_name(item.get("new_name"))
                reason = cell(str(item.get("reason") or "").strip(), 90)
                if not new or generic_window(new):
                    continue
                if kind == "sessions":
                    old = known.get(label, {}).get("name")
                    if old and generic_session(old) and new != old and not generic_session(new):
                        sessions_wanted[label] = (new, reason)
                    continue
                key = (label, str(item.get("window", "")))
                old = windows.get(key)
                if old is not None and generic_window(old) and new != old:
                    windows_wanted[key] = (new, reason)
    return sessions_wanted, windows_wanted


def _free(base: str, used: set[str]) -> str:
    new, n = base, 2
    while new in used:
        suffix = f"-{n}"
        new = base[: 12 - len(suffix)] + suffix
        n += 1
    return new


def rename_plan(tree: list[dict], *answers: dict) -> tuple[dict, dict]:
    """(session changes, window changes), both in tree order, without two equal names on one
    server or in one session."""
    wanted_sessions, wanted_windows = _wanted(tree, list(answers))
    used: dict[str, set] = {}
    for s in tree:
        if s["session"] not in wanted_sessions:
            used.setdefault(s["socket"], set()).add(s["name"])
    session_changes = {}
    for s in tree:
        if s["session"] not in wanted_sessions:
            continue
        base, reason = wanted_sessions[s["session"]]
        taken = used.setdefault(s["socket"], set())
        new = _free(base, taken)
        taken.add(new)
        session_changes[s["session"]] = (new, reason)
    window_changes = {}
    for s in tree:
        label = s["session"]
        taken = {w["name"] for w in s["windows"] if (label, w["index"]) not in wanted_windows}
        for w in s["windows"]:
            key = (label, w["index"])
            if key in wanted_windows:
                base, reason = wanted_windows[key]
                new = _free(base, taken)
                taken.add(new)
                window_changes[key] = (new, reason)
    return session_changes, window_changes


def print_rename_plan(host: str, tree: list[dict], sessions: dict, windows: dict) -> None:
    def why(reason: str) -> str:
        return f"  ({reason})" if reason else ""

    print(f"{host}:")
    for s in tree:
        if s["kept_out"]:
            continue
        label = s["session"]
        if label in sessions:
            new, reason = sessions[label]
            print(f"  session {cell(label, 80)} -> {new}{why(reason)}")
        else:
            print(f"  session {cell(label, 80)} (keep)")
        for w in s["windows"]:
            shown = f"{w['index']}:{cell(w['name'], 80)}"
            if (label, w["index"]) in windows:
                new, reason = windows[(label, w["index"])]
                print(f"    {shown} -> {new}{why(reason)}")
            else:
                print(f"    {shown} (keep)")


def _tmux(conf, socket: str, *words: str) -> bool:
    target = openers.Target(conf.name, conf.local, socket, "")
    return places.run_tmux(target, list(words))[0] == 0


def _failed(what: str) -> int:
    print(f"failed to rename {cell(what, 100)}", file=sys.stderr)
    return 1


def _rename_sessions(conf, socket: str, current: set, pending: dict) -> int:
    """`pending`: {old name: (target, new)}. A name whose new name is still taken waits; a
    cycle such as 0 -> logs -> 0 goes through a temporary name."""
    failed = 0
    while pending:
        progressed = False
        for old, (target, new) in list(pending.items()):
            if new in current:
                continue
            if _tmux(conf, socket, "rename-session", "-t", target, new):
                current.discard(old)
                current.add(new)
            else:
                failed += _failed(f"session {old}")
            del pending[old]
            progressed = True
        if pending and not progressed:
            old = next(iter(pending))
            target, new = pending.pop(old)
            n = 0
            while f"rn-tmp-{n}" in current:
                n += 1
            temporary = f"rn-tmp-{n}"
            if not _tmux(conf, socket, "rename-session", "-t", target, temporary):
                failed += _failed(f"session {old}")
                continue
            current.discard(old)
            current.add(temporary)
            pending[temporary] = (places.session_target(temporary), new)
    return failed


def apply_renames(conf, tree: list[dict], sessions: dict, windows: dict) -> int:
    """Windows first, while their sessions still have their names. Returns how many failed."""
    failed = 0
    for s in tree:
        for w in s["windows"]:
            key = (s["session"], w["index"])
            if key not in windows:
                continue
            pane = w["panes"][0]["id"]
            target = places.window_target(s["name"], int(w["index"]), pane)
            if not _tmux(conf, s["socket"], "rename-window", "-t", target, windows[key][0]):
                failed += _failed(f"window {s['name']}:{w['index']}")
    for socket in dict.fromkeys(s["socket"] for s in tree):
        mine = [s for s in tree if s["socket"] == socket]
        pending = {
            s["name"]: (places.session_target(s["name"], s["pane"]), sessions[s["session"]][0])
            for s in mine
            if s["session"] in sessions
        }
        failed += _rename_sessions(conf, socket, {s["name"] for s in mine}, pending)
    return failed


def _sockets(booted, conf) -> list[str]:
    """The person's own servers: the default one and the extra sockets, not the program's."""
    from agentctl_core.tmux.server import default_server

    found = listing.sockets_for(conf, paths=booted.paths, config=booted.config, records=[])
    if not conf.local:
        return found
    own = os.path.realpath(default_server(booted.paths, booted.config).socket)
    return [s for s in found if s == "-" or os.path.realpath(s) != own]


def read_tree(booted, conf, keep=None) -> list[dict]:
    from agentctl_core.kernel.errors import Refused
    from agentctl_core.tmux.server import default_server

    tmux = default_server(booted.paths, booted.config).tmux_bin if conf.local else "tmux"
    argv = ["sh", "-c", TREE_SH, "sh", tmux, *_sockets(booted, conf)]
    code, out, err = listing.run_on(conf, argv, READ_S)
    if code == 127:
        raise Refused("unsupported", f"tmux is not installed on {conf.name}")
    if code != 0:
        raise Refused("host_down", f"{conf.name}: {listing.reason(code, err)}")
    return rename_tree(out, keep)


def _home(conf) -> str:
    if conf.local:
        return os.path.expanduser("~")
    code, out, _ = listing.run_on(conf, ["sh", "-c", 'printf %s "$HOME"'])
    return out.strip() if code == 0 and out.strip() else "/nonexistent"


def cmd_rename(booted, host: str | None, *, dry_run: bool, yes: bool, use_model: bool) -> int:
    from agentctl_core.hosts import inventory
    from agentctl_core.kernel.errors import Refused

    name = host or inventory.own()
    conf = inventory.get(name)
    if conf is None:
        raise Refused("bad_request", f"{cell(name, 80)} is not a machine of this inventory")
    keep = None
    if not conf.tmux:  # its sessions are the "<number>-..." ones kept on this machine
        from actl_tmux_launcher.ui.tree import proxy_owner

        others = [
            {"host": c.name, "number": c.number or "", "tmux": c.tmux}
            for c in inventory.hosts(booted.config)
        ]

        def keep(session):
            return proxy_owner(session, others) == name

        conf = inventory.get(inventory.own())
    print(f"reading tmux on {conf.name}...", file=sys.stderr)
    tree = read_tree(booted, conf, keep)
    if all(s["kept_out"] for s in tree):
        print(f"no tmux sessions found on {name}.", file=sys.stderr)
        return 0
    home = _home(conf)
    proposals = [naming.builtin_names(tree, home)]
    if use_model:
        kept = settings.registered()
        shown = [s for s in tree if not s["kept_out"]]
        model = kept.settings().model
        proposals.append(naming.ask(shown, model, kept.store("rename"), home, name))
    sessions, windows = rename_plan(tree, *proposals)
    if not sessions and not windows:
        print("nothing to rename.")
        return 0
    print_rename_plan(name, tree, sessions, windows)
    if dry_run:
        return 0
    if not yes:
        if not sys.stdin.isatty():
            print("dry run (stdin is not a terminal; use --yes to apply).")
            return 0
        try:
            answer = input("Apply these renames? [y/N] ")
        except EOFError:
            return 0
        if answer.strip().lower() not in ("y", "yes"):
            print("aborted.")
            return 0
    failed = apply_renames(conf, tree, sessions, windows)
    done = f"renamed {len(windows)} window(s), {len(sessions)} session(s)"
    print(f"{done}, {failed} of them failed" if failed else done)
    return 1 if failed else 0
