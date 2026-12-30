"""Invented data: builds and a deploy on made-up machines."""

from __future__ import annotations

import os
from pathlib import Path

# read at import: core's test isolation later clears the ORBERAD_* variables
SHOTS = os.environ.get("ORBERAD_SHOTS")
REPO = Path(__file__).resolve().parents[1]
T = 1_900_000_000.0  # a time in 2030

HOSTILE = (
    "$(touch HIT)",
    "`touch HIT`",
    "'; touch HIT; '",
    "x)+execute(touch HIT)",
    "{1}{q}",
    "#(touch HIT)",
    "\x1b]52;c;aGk=\x07",
    "\x1b]0;title\x07",
    "\x1b[2J",
    "\x1b_Ga=T;AAAA\x1b\\",
    "a\tb",
    "a\nb",
    "up\u202edown",
    "-x",
    "$1",
    "%0",
    "a.b c",
    "x;",
)


def window(index: int, name: str, pane: str, active: bool = False) -> dict:
    return {"index": index, "name": name, "active": active, "pane": pane}


def session(name: str, *windows: dict, socket: str = "/run/t/default") -> dict:
    return {"name": name, "socket": socket, "attached": False, "windows": list(windows)}


def host(name: str, *sessions: dict, **extra) -> dict:
    found = {
        "host": name,
        "local": name == "box1",
        "number": name[-1],
        "group": "",
        "colour": 100 + int(name[-1]),
        "tmux": True,
        "asked_at": T,
        "read_at": T,
        "status": "ok",
        "error": "",
        "sockets": ["/run/t/default"],
        "sessions": list(sessions),
    }
    return {**found, **extra}


def hosts() -> list[dict]:
    return [
        host(
            "box1",
            session("builds", window(0, "logs", "%1", True), window(1, "docs", "%2")),
            session("3-0", window(0, "bash", "%3", True)),
            session("0", window(0, "bash", "%4", True)),
        ),
        host("box2", session("deploy", window(0, "notes", "%5", True))),
        host("box3", tmux=False),
        host("box4", status="down", error="does not answer"),
    ]


def agent(ref: str, title: str, word: str, **extra) -> dict:
    found = {
        "ref": ref,
        "sid": ref[-5:],
        "host": "box1",
        "word": word,
        "title": title,
        "place": "builds",
        "cwd": "/srv/demo-project",
        "kind": "fake",
        "model": "a-small-model",
        "main": True,
        "sub": False,
        "group_id": None,
        "unseen": False,
        "since": "2030-03-17T12:00:00Z",
        "since_at": T,
        "last": T,
        "attention": "",
        "options": [],
        "question": False,
        "loc": None,
    }
    return {**found, **extra}


def loc(session: str, window: int, pane: str) -> dict:
    return {
        "socket": "/run/t/default",
        "session": session,
        "by_pane": False,
        "window": window,
        "pane": pane,
    }


def agents() -> list[dict]:
    return [
        agent(
            "box1/fake-aaaaa",
            "may I open the rack?",
            "needs_permission",
            group_id="g-deploy",
            attention="open the rack",
            options=[{"n": 1, "label": "Yes"}, {"n": 2, "label": "No"}],
            loc=loc("builds", 1, "%2"),
        ),
        agent(
            "box2/fake-bbbbb",
            "which notes go in first?",
            "waiting_input",
            host="box2",
            place="deploy",
            group_id="g-deploy",
            question=True,
            loc=loc("deploy", 0, "%5"),
        ),
        agent(
            "box1/fake-ccccc",
            "draw the release chart",
            "done",
            unseen=True,
            group_id="g-deploy",
        ),
        agent(
            "box1/fake-ddddd",
            "count the spare cables",
            "working",
            group_id="g-builds",
            loc=loc("builds", 0, "%1"),
        ),
        agent(
            "box1/fake-eeeee",
            "check one job",
            "working",
            sub=True,
            main=False,
            group_id="g-builds",
        ),
    ]


def fleet() -> dict:
    return {
        "asked_at": T,
        "read_at": T,
        "stale": False,
        "agents": agents(),
        "groups": [
            {"id": "g-builds", "name": "Builds", "colour": 114, "order": 1, "collapsed": False},
            {"id": "g-deploy", "name": "Deploy", "colour": 179, "order": 2, "collapsed": False},
        ],
    }
