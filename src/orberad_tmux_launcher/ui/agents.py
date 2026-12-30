"""The agents page: one line per agent, in the order core ranks them, optionally under
project-group header lines."""

from __future__ import annotations

import time
from dataclasses import replace

from orberad_tmux_launcher.ui.base import (
    BADGES,
    BLOCKED,
    BOLD,
    DETAIL_STYLES,
    DIM,
    ITALIC,
    NEEDS_YOU,
    NEW_AGENT_STYLE,
    RED,
    RESET,
    STATE_STYLES,
    Row,
    age,
    highlight,
    host_style,
    list_width,
    token,
)
from orberad_tmux_launcher.ui.clean import cell, fit, width
from orberad_tmux_launcher.ui.rundir import last_look, new_agent_token

UNGROUPED = "ungrouped"
NARROW_LIST = 90  # below: no model and kind columns
TINY_LIST = 60  # below: no place column either


def parse_query(query: str) -> tuple[list[str], int | None]:
    """(terms, line number to jump to). A query that is just a number shows
    the whole tree and jumps to that line instead of searching."""
    q = query.strip()
    if q.isascii() and q.isdigit():
        return [], int(q)
    return q.lower().split(), None


def is_new(agent: dict, looked: float) -> bool:
    """State changed after the page was last closed. Never closed marks nothing: everything
    would be new."""
    return bool(looked) and agent.get("since_at", 0) > looked


def visible_agents(state: dict, terms: list[str]) -> list[dict]:
    """The agents after the attention, new and main filters and the search terms."""
    mode, looked = state["mode"], last_look(state)
    shown = []
    for a in state["fleet"]["agents"]:
        if a.get("gone"):  # ended a moment ago, the next reading confirms it
            continue
        if mode["attention"] and a["word"] not in NEEDS_YOU:
            continue
        if mode["new"] and not is_new(a, looked):
            continue
        if not a["main"] and not mode["all"]:
            continue
        loc = a.get("loc") or {}
        text = (
            f"{a['host']} {loc.get('session', '')} {a['kind']} {a['model']} {a['word']} "
            f"{a['attention']} {a['title']} {a['cwd']} {a['place']}"
        )
        if all(t in text.lower() for t in terms):
            shown.append(a)
    return shown


def group_folded(section: dict, collapsed: dict) -> bool:
    """An explicit fold choice wins; otherwise the group's own default."""
    key = section["id"]
    return bool(collapsed[key]) if key in collapsed else bool(section.get("collapsed"))


def fold_state(state: dict) -> dict:
    return state["mode"].get("collapsed") or {}


def agent_sections(shown: list[dict], groups: list[dict]) -> list[dict]:
    """The shown agents by project group, the groups in their order, the rest last."""
    known = {g["id"]: g for g in groups}
    members: dict[str, list[dict]] = {}
    for a in shown:
        gid = a.get("group_id") if a.get("group_id") in known else UNGROUPED
        members.setdefault(gid, []).append(a)
    order = [g["id"] for g in sorted(groups, key=lambda g: (g.get("order", 0), g["name"]))]
    sections = []
    for gid in [*order, UNGROUPED]:
        if gid in members:
            base = known.get(gid) or {"id": UNGROUPED, "name": "Ungrouped", "colour": None}
            sections.append({**base, "agents": members[gid]})
    return sections


def fold_patch(sections: list[dict], collapsed: dict, only: str | None = None) -> dict:
    """What to store: `only` flips one group; otherwise everything folds, or unfolds when all
    are folded."""
    if only is not None:
        return {only: not any(group_folded(s, collapsed) for s in sections if s["id"] == only)}
    fold = not all(group_folded(s, collapsed) for s in sections)
    return {s["id"]: fold for s in sections}


def group_counts(agents: list[dict]) -> str:
    """ "?1 ▶2 ✓1": blocked, working, limited and done members."""
    kinds = (
        ("waiting_input", {"needs_permission", "waiting_input", "error"}),
        ("working", {"working"}),
        ("limited", {"limited"}),
        ("done", {"done"}),
    )
    return " ".join(
        f"{BADGES[glyph]}{n}"
        for glyph, words in kinds
        if (n := sum(1 for a in agents if a["word"] in words))
    )


def group_chip(agent: dict, groups: dict, on: bool) -> str:
    """A ▌ in the project group's colour; a blank for ungrouped rows once any row has one."""
    if not on:
        return ""
    group = groups.get(agent.get("group_id"))
    return f"\033[38;5;{group['colour'] % 256}m▌{RESET}" if group else " "


def group_header_line(section: dict, folded: bool) -> Row:
    """`── name ──  ?1 ▶2` in the group's colour; a folded one says how many it hides."""
    colour = section.get("colour")
    style = f"\033[1;38;5;{colour % 256}m" if colour is not None else DIM
    counts = group_counts(section["agents"])
    tail = f" {DIM}▸ {len(section['agents'])} hidden · enter unfolds{RESET}" if folded else ""
    text = f"{style}── {section['name']} ──{RESET}" + (f"  {counts}" if counts else "") + tail
    return Row(token("g", section["id"]), text)


def group_preview(state: dict, gid: str) -> str:
    """The member list under a header line."""
    sections = agent_sections(visible_agents(state, []), state["fleet"]["groups"])
    section = next((s for s in sections if s["id"] == gid), None)
    if section is None:
        return "That group has no agents here any more."
    head = f"{section['name']} ({len(section['agents'])} agents)  {group_counts(section['agents'])}"
    lines = [head.rstrip()]
    for a in section["agents"]:
        text = f"{BADGES.get(a['word'], ' ')} {a['host']} {a['place']}  {a['title'][:60]}"
        lines.append(text.rstrip())
    return "\n".join(lines)


def _where(a: dict) -> str:
    loc = a.get("loc")
    return f"{loc['session']}:{loc['window']}" if loc else "no tmux"


def _widths(agents: list[dict], size: int) -> dict[str, int]:
    def widest(values, limit: int) -> int:
        return min(limit, max((width(v) for v in values), default=0))

    narrow, tiny = size < NARROW_LIST, size < TINY_LIST
    return {
        "host": widest((a["host"] for a in agents), 8 if narrow else 18),
        "where": widest((_where(a) for a in agents), 16 if narrow else 26),
        "model": 0 if narrow else widest((a["model"] for a in agents), 16),
        "kind": 0 if narrow else widest((a["kind"] for a in agents), 10),
        "place": 0 if tiny else widest((a["place"] for a in agents), 16 if narrow else 28),
        "sub": 1 if any(a["sub"] for a in agents) else 0,
        "age": 3 if tiny else 4,
    }


def _agent_row(a: dict, view: dict) -> Row:
    """group chip, unseen mark, state │ machine │ session:window … title or attention."""
    word, w, terms = a["word"], view["widths"], view["terms"]
    says = word in BLOCKED | {"background"} and a["attention"]
    detail = a["attention"] if says else a["title"]
    unseen = a["unseen"] or is_new(a, view["looked"])
    mark = f"{BOLD}•{RESET}" if unseen else " "
    glyph = f"{STATE_STYLES.get(word, '')}{BADGES.get(word, ' ')}{RESET}"
    cells = [(BOLD, _where(a), w["where"])]
    cells.append(("", a["model"], w["model"]))
    cells.append((DIM, a["kind"], w["kind"]))
    cells.append((ITALIC, a["place"], w["place"]))
    cells.append(("", "⤷" if a["sub"] else "", w["sub"]))
    cells.append((DIM, age(a["last"]), w["age"]))
    taken = [size for _, _, size in cells if size]
    used = 4 + (3 if view["chips"] else 2) + 3 + w["host"] + 3 + sum(taken) + len(taken)
    style = DIM if a["sub"] else DETAIL_STYLES.get(word, "")
    cells.append((style, detail, max(8, view["size"] - used)))

    def paint(style: str, text: str, size: int) -> str:
        return f"{style}{highlight(fit(text, size), terms)}{RESET}"

    bar = f" {DIM}│{RESET} "  # state │ machine │ session, the rest spaced
    shown = (
        group_chip(a, view["groups"], view["chips"])
        + mark
        + glyph
        + bar
        + paint(host_style(view["colours"].get(a["host"], 7)), a["host"], w["host"])
        + bar
        + " ".join(paint(style, text, size) for style, text, size in cells if size)
    )
    return Row(token("a", a["ref"]), shown.rstrip(), host=a["host"])


def _footer(state: dict, rows: list[Row]) -> list[Row]:
    out = []
    if not rows:
        what = "needs attention" if state["mode"]["attention"] else "running"
        out.append(Row("", f"{DIM}no agents {what}{RESET}"))
    waiting = [h["host"] for h in state["hosts"] if h.get("status") == "asked"]
    if waiting or not state["fleet"].get("read_at"):
        out.append(Row("", f"{DIM}waiting for {', '.join(waiting) or 'the agents'}{RESET}"))
    for h in state["hosts"]:
        if h.get("status") == "down":
            why = cell(f"{h['host']}: {h.get('error', '')}", 80)
            out.append(Row("", f"{RED}{why}{RESET}"))
    return out


def agents_list(state: dict, query: str) -> list[Row]:
    """One line per agent; with alt-g under group header lines."""
    terms, _ = parse_query(query)
    shown = visible_agents(state, terms)
    groups = state["fleet"]["groups"]
    layout: list[tuple] = []  # ("header", section, folded) | ("agent", agent)
    if state["mode"]["by_group"]:
        collapsed = fold_state(state)
        for section in agent_sections(shown, groups):
            # a search shows its matches whatever is folded
            folded = group_folded(section, collapsed) and not terms
            layout.append(("header", section, folded))
            if not folded:
                layout += [("agent", a) for a in section["agents"]]
    else:
        layout = [("agent", a) for a in shown]
    rows_of = [item[1] for item in layout if item[0] == "agent"]
    size = list_width()
    known = {g["id"]: g for g in groups}
    view = {
        "widths": _widths(rows_of, size),
        "size": size,
        "terms": terms,
        "groups": known,
        "chips": any(a.get("group_id") in known for a in rows_of),
        "looked": last_look(state),
        "colours": {h["host"]: h["colour"] for h in state["hosts"]},
    }
    out: list[Row] = []
    number = 0
    for item in layout:
        if item[0] == "header":
            out.append(group_header_line(item[1], item[2]))
            continue
        number += 1
        row = _agent_row(item[1], view)
        out.append(replace(row, number=number))
    if not state["mode"]["attention"] and all(t in "+ new agent" for t in terms):
        new = f"{NEW_AGENT_STYLE}+ new agent{RESET}"
        out.append(Row(new_agent_token(), new, number + 1))
    return out + _footer(state, [r for r in out if r.token])


def agents_header(state: dict) -> str:
    """Fleet counts only: the keys are on ?."""
    mode = state["mode"]
    mains = [a for a in state["fleet"]["agents"] if a["main"] and not a.get("gone")]
    counts = {
        "waiting_input": sum(
            a["word"] in {"needs_permission", "waiting_input", "error"} for a in mains
        ),
        "working": sum(a["word"] in {"working", "background"} for a in mains),
        "done": sum(a["word"] == "done" for a in mains),
    }
    looked = last_look(state)
    fresh = sum(is_new(a, looked) for a in mains)
    title = "agents" + (" (all)" if mode["all"] else "")
    title += " (by group)" if mode["by_group"] else ""
    title += " (needs you)" if mode["attention"] else ""
    title += " (new)" if mode["new"] else ""
    head = f"{title}: " + " ".join(f"{BADGES[k]}{n}" for k, n in counts.items())
    if fresh:
        head += f" · {fresh} new since {time.strftime('%H:%M', time.localtime(looked))}"
    return head
