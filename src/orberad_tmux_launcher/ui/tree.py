"""The sessions page: machine, sessions, windows.

Machines are listed in inventory order. Those with no sessions, the unreachable ones and the
ones still being read are folded into short summary lines, and get a line of their own only
when a search is typed (so Enter on it can start a new session there). Every tree line takes a
number, the same while searching. A machine without tmux shows the sessions kept for it on the
other machines."""

from __future__ import annotations

import os

from orberad_tmux_launcher.ui import agents
from orberad_tmux_launcher.ui.base import (
    BADGES,
    BLOCKED,
    DIM,
    GREEN,
    RED,
    RESET,
    STATE_STYLES,
    YELLOW,
    Row,
    age,
    agent_counts,
    highlight,
    host_style,
    list_width,
    section_header,
    session_prefix,
    token,
    worst,
)
from orberad_tmux_launcher.ui.clean import cell, plain, width
from orberad_tmux_launcher.ui.rundir import idle_token, session_token, window_token


def proxy_owner(session: str, hosts: list[dict]) -> str | None:
    """The machine without tmux that a session stands for (its name or number, alone or
    followed by "-..."), or None."""
    for h in hosts:
        if not h.get("tmux", True):
            names = [h["host"], session_prefix(h.get("number", ""), h["host"])]
            if any(session == n or session.startswith(n + "-") for n in names):
                return h["host"]
    return None


def adopt_proxied_sessions(hosts: list[dict]) -> list[dict]:
    """Machines without tmux get, as their sessions, the ones kept for them on an own machine
    (one outside the groups), each tagged with that machine; those sessions then no longer
    appear under it."""
    adopted: dict[str, list[dict]] = {}
    out = []
    for data in hosts:
        keep = []
        for session in data.get("sessions", []):
            own = data.get("tmux", True) and not data.get("group")
            proxy = proxy_owner(session["name"], hosts) if own else None
            if proxy:
                adopted.setdefault(proxy, []).append({**session, "on": data["host"]})
            else:
                keep.append(session)
        out.append({**data, "sessions": keep})
    for data in out:
        if data["host"] in adopted:
            data["sessions"] = adopted[data["host"]]
    return out


def idle_hosts(hosts: list[dict]) -> list[dict]:
    """The machines that answered and have no session."""
    return [h for h in hosts if h.get("status") == "ok" and not h.get("sessions")]


def _words(state: dict, hosts: list[dict]) -> dict[tuple, list[str]]:
    """The states of the agents in each window, keyed (host, socket, session, window)."""
    local = {h["host"] for h in hosts if h.get("local")}
    found: dict[tuple, list[str]] = {}
    for agent in state["fleet"]["agents"]:
        loc = agent.get("loc")
        if loc:
            socket = os.path.realpath(loc["socket"]) if agent["host"] in local else loc["socket"]
            key = (agent["host"], socket, loc["session"], loc["window"])
            found.setdefault(key, []).append(agent["word"])
    return found


def _searchable(words: list[str]) -> str:
    return " ".join(words) + (" blocked" if BLOCKED & set(words) else "")


class _Host:
    """The lines of one machine that has sessions."""

    def __init__(self, data: dict, states: dict, local: set, terms: list[str]) -> None:
        self.data, self.states, self.local, self.terms = data, states, local, terms
        self.name = data["host"]
        self.nodes: list[tuple[str, str, bool]] = []  # token, text, shown

    def agents_of(self, session: dict, window: dict) -> list[str]:
        server, socket = session.get("on", self.name), session["socket"]
        if server in self.local:
            socket = os.path.realpath(socket)
        return self.states.get((server, socket, session["name"], window["index"]), [])

    def keeps(self, session: dict, window: dict) -> bool:
        words = _searchable(self.agents_of(session, window))
        text = f"{self.name} {session['name']} {window['index']}:{window['name']} {words}"
        return all(t in text.lower() for t in self.terms)

    def info(self, session: dict, count: int) -> str:
        parts = [f"{count} win", *(["attached"] if session.get("attached") else [])]
        if session.get("on", self.name) != self.name:
            parts.append(f"on {session['on']}")
        sockets = self.data.get("sockets") or []
        if sockets and session["socket"] != sockets[0] and not session.get("on"):
            parts.append(os.path.basename(session["socket"]))
        return f"  {DIM}({', '.join(parts)}){RESET}"

    def window_label(self, session: dict, window: dict) -> str:
        mark = f" {GREEN}●{RESET}" if window.get("active") else ""
        top = worst(self.agents_of(session, window))
        if top:
            mark += f" {STATE_STYLES[top]}{BADGES[top]}{RESET}"
        return highlight(f"{window['index']}:{window['name']}", self.terms) + mark

    def add_window(self, session: dict, window: dict, text: str) -> None:
        server = session.get("on", self.name)
        key = session.get("key") or session["name"]
        ident = window_token(server, session["socket"], key, window["index"])
        self.nodes.append((ident, text, self.keeps(session, window)))

    def add_session(self, session: dict, last: bool) -> None:
        branch = "└─" if last else "├─"
        name = f"{YELLOW}{highlight(session['name'], self.terms)}{RESET}"
        windows = session["windows"]
        words = [w for window in windows for w in self.agents_of(session, window)]
        counts = agent_counts(words)
        server = session.get("on", self.name)
        ident = session_token(server, session["socket"], session.get("key") or session["name"])
        text = f"{branch} {name}{self.info(session, len(windows))}" + (
            f"  {counts}" if counts else ""
        )
        shown = [w for w in windows if self.keeps(session, w)]
        self.nodes.append((ident, text, bool(shown)))
        stem = "   " if last else "│  "
        for window in windows:
            twig = "└─" if shown and window is shown[-1] else "├─"
            self.add_window(session, window, f"{stem}{twig} {self.window_label(session, window)}")


def host_tree(
    data: dict, states: dict, local: set, terms: list[str], number: int
) -> tuple[list[Row], int]:
    """Tree lines of a machine with sessions, keeping only windows that match every term (plus
    their session and machine lines). Returns (rows, next number)."""
    host = _Host(data, states, local, terms)
    name, sessions = host.name, data["sessions"]
    # Branches follow the filtered tree, so └─ marks the last line shown.
    shown = [s for s in sessions if any(host.keeps(s, w) for w in s["windows"])]
    for session in sessions:
        host.add_session(session, session is (shown or sessions)[-1])
    every = [w for s in sessions for window in s["windows"] for w in host.agents_of(s, window)]
    badge = agent_counts(every)
    head = f"{host_style(data['colour'])}{highlight(name, terms)}{RESET}" + (
        f"  {badge}" if badge else ""
    )
    down = data.get("status") == "down"
    if down:
        seen = age(data.get("read_at"))
        note = data.get("error", "") + (f" · rows from {seen} ago" if seen else "")
        head += f"  {RED}{cell(note, 100)}{RESET}"
    nodes = [(token("h", name), head, any(n[2] for n in host.nodes)), *host.nodes]
    rows = []
    for i, (ident, shown, keep) in enumerate(nodes):
        if keep:  # the last known rows of a machine that is down stay, dimmed
            text = f"{DIM}{plain(shown)}{RESET}" if down and i else shown
            rows.append(Row(ident, text, number + i + 1))
    return rows, number + len(nodes)


def summary_lines(label: str, hosts: list, colour: str = DIM, ident: str = "") -> list[Row]:
    """Lines standing for several folded machines, [(number or None, name)], wrapped to the
    list width. With `ident` each one selects the whole set."""
    label = f"{label} (⏎ new session)" if ident else label
    indent = 4 + 3 + width(label) + 2  # number gutter, "   ", "label: "
    items = [f"{num} {n}" if num else n for num, n in hosts]
    wrapped: list[list[str]] = []
    current: list[str] = []
    for item in items:
        if current and indent + width("  ".join([*current, item])) > list_width():
            wrapped.append(current)
            current = []
        current.append(item)
    wrapped.append(current)
    out = []
    for i, part in enumerate(wrapped):
        lead = f"   {colour}{label}:{RESET} " if i == 0 else " " * (indent - 4)
        out.append(Row(ident, f"{lead}{DIM}{'  '.join(part)}{RESET}"))
    return out


def _section(members: list[dict], state: dict, terms: list, unfold: bool, number: int, local):
    states = _words(state, state["hosts"])
    body: list[Row] = []
    waiting, idle, failed, bare = [], [], {}, []
    for data in members:
        name, status = data["host"], data.get("status")
        if data.get("sessions"):
            rows, number = host_tree(data, states, local, terms, number)
            body += rows
            continue
        number += 1
        if unfold:
            if all(t in name.lower() for t in terms):
                note = f"{DIM}(no sessions){RESET}"
                if status == "down":
                    note = f"{RED}({data.get('error', '')}){RESET}"
                elif status == "no_tmux":
                    note = f"{RED}(tmux is not installed on {name}){RESET}"
                elif status == "asked":
                    note = f"{DIM}(waiting){RESET}"
                text = f"{host_style(data['colour'])}{highlight(name, terms)}{RESET}  {note}"
                body.append(Row(token("h", name), text, number))
        elif status == "down":
            failed.setdefault(data.get("error", ""), []).append((number, name))
        elif status == "no_tmux":
            bare.append(name)
        elif status == "asked":
            waiting.append((None, name))
        else:
            idle.append((number, name))
    if not unfold:
        if idle:
            body += summary_lines("no sessions", idle, ident=idle_token())
        for why, names in failed.items():
            body += summary_lines(why, names, RED)
        body += [Row("", f"   {RED}tmux is not installed on {name}{RESET}") for name in bare]
        if waiting:
            body += summary_lines("waiting", waiting)
    return body, number


def tree(state: dict, query: str) -> list[Row]:
    """All lines of the current page."""
    if state["mode"].get("page") == "agents":
        return agents.agents_list(state, query)
    terms, _ = agents.parse_query(query)
    unfold = bool(query.strip())
    hosts = adopt_proxied_sessions(state["hosts"])
    hosts = [h for h in hosts if h.get("status") != "off"]
    local = {h["host"] for h in hosts if h.get("local")}
    labels = list(dict.fromkeys(h.get("group", "") for h in hosts))
    out: list[Row] = []
    number = 0
    for label in sorted(labels, key=bool):
        members = [h for h in hosts if h.get("group", "") == label]
        body, number = _section(members, state, terms, unfold, number, local)
        if any(labels) and (body or not unfold):
            out.append(section_header(label or "machines"))
        out += body
    return out
