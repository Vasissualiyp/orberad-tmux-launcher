"""Reading the machines and the agents: one pass for `list`, and the fetcher that keeps an
open picker up to date."""

from __future__ import annotations

import contextlib
import math
import os
import threading
import time
from collections.abc import Callable

from actl_tmux_launcher import listing, settings
from actl_tmux_launcher.ui import base, rundir
from actl_tmux_launcher.ui.clean import cell

WORKERS = 8
POLL_WANTED_S = 0.25


def host_colour(conf, position: int) -> int:
    return conf.colour if conf.colour is not None else base.PALETTE[position % len(base.PALETTE)]


def host_head(conf, position: int) -> dict:
    return {
        "host": conf.name,
        "local": conf.local,
        "number": conf.number or "",
        "group": cell(conf.group, 40),
        "colour": host_colour(conf, position),
        "tmux": conf.tmux,
    }


def fetch_host(booted, conf, position: int, records: list) -> dict:
    """The host file of one machine."""
    from agentctl_core.tmux.server import default_server

    head = {**host_head(conf, position), "asked_at": time.time()}
    paths, config = booted.paths, booted.config
    try:
        sockets = listing.sockets_for(conf, paths=paths, config=config, records=records)
        tmux_bin = default_server(paths, config).tmux_bin if conf.local else "tmux"
        found = listing.read_host(conf, sockets, tmux_bin=tmux_bin)
    except Exception as error:  # one machine never stops the others
        found = {"status": "down", "error": cell(error, 80), "sessions": [], "sockets": []}
    return {**head, **found, "read_at": time.time()}


def keep_rows(old: dict, new: dict) -> dict:
    """A machine that stopped answering keeps the rows last read from it, with their age. So does
    the list of agents."""
    if new.get("failed"):
        return {**old, "asked_at": new["asked_at"], "stale": True}
    if new.get("status") != "down" or not old.get("sessions"):
        return new
    kept = {k: old[k] for k in ("sessions", "sockets", "read_at") if k in old}
    return {**new, **kept}


def _location(loc, local: bool) -> dict | None:
    if loc is None or not loc.pane_id:
        return None
    socket = os.path.realpath(loc.socket) if local else loc.socket
    session = cell(loc.session, listing.NAME_MAX)
    return {
        "socket": socket,
        "session": session,
        "by_pane": session != loc.session,
        "window": loc.window,
        "pane": loc.pane_id,
    }


def agents_from_snapshot(fleet, locations: dict, own: str) -> list[dict]:
    """Cards as the rows and badges need them, in core's order; every text is cleaned."""
    from agentctl_core.kernel.clock import parse

    agents = []
    for card in fleet.cards:
        if card.state == "dead" or card.dismissed:
            continue
        options = card.permission.options if card.permission else ()
        agents.append(
            {
                "ref": card.ref,
                "sid": cell(card.sid, 20),
                "host": card.host,
                "word": card.word,
                "title": cell(card.title, 120),
                "place": cell(card.place, 80),
                "cwd": cell(card.cwd, 200),
                "kind": cell(card.kind, 20),
                "model": cell(card.model, 40),
                "main": card.main,
                "sub": card.sub,
                "group_id": card.group_id,
                "unseen": card.unseen,
                "since": card.state_since,
                "since_at": parse(card.state_since),
                "last": parse(card.last_event_at) or parse(card.state_since),
                "attention": cell(card.attention, 160),
                "options": [{"n": o.n, "label": cell(o.label, 120)} for o in options],
                "question": card.question is not None,
                "loc": _location(locations.get(card.ref), card.host == own),
            }
        )
    return agents


def fleet_data(booted, *, wait: float, fresh: bool = False) -> dict:
    """The fleet file."""
    from agentctl_core import groups
    from agentctl_core.hosts import fleet, inventory
    from agentctl_core.model import ids

    asked = time.time()
    max_age = 0 if fresh else None
    try:
        snapshot = fleet.snapshot(all=True, max_age=max_age, wait=wait)
        with contextlib.suppress(Exception):  # without groups the agents are still shown
            snapshot = groups.annotate(snapshot)
        records = fleet.records(max_age=math.inf, wait=0)
        locations = {ids.ref(r.host, r.key): r.tmux for r in records}
        agents = agents_from_snapshot(snapshot, locations, inventory.own())
    except Exception as error:
        booted_log(f"reading the agents failed: {error}")
        return {"asked_at": asked, "failed": True, "stale": True, "agents": [], "groups": []}
    return {
        "asked_at": asked,
        "read_at": time.time(),
        "stale": any(h.stale for h in snapshot.hosts),
        "agents": agents,
        "groups": [
            {
                "id": g.id,
                "name": cell(g.name, 60),
                "colour": int(g.colour),
                "order": g.order,
                "collapsed": g.collapsed,
            }
            for g in snapshot.groups
        ],
    }


def booted_log(text: str) -> None:
    import sys

    print(cell(text, 300), file=sys.stderr, flush=True)


def fetch_all(booted, write: Callable[[str, dict], None], *, fresh: bool = False) -> None:
    """One pass: a thread for each machine (at most 8 at once) and one for the fleet; each
    answer is given to `write` as it comes. A machine whose agents turn out to sit on a tmux
    server that was not asked is read again."""
    from agentctl_core.hosts import inventory

    confs = inventory.hosts(booted.config)
    records = _records()
    slots = threading.Semaphore(WORKERS)
    wait = min(10.0, max((c.timeout for c in confs), default=10.0))

    def one_host(position: int, conf) -> None:
        with slots:
            write(f"hosts/{position}.json", fetch_host(booted, conf, position, records))

    def agents() -> None:
        write("fleet.json", fleet_data(booted, wait=wait, fresh=fresh))

    threads = [threading.Thread(target=one_host, args=(n, c)) for n, c in enumerate(confs)]
    threads.append(threading.Thread(target=agents))
    for thread in threads:
        thread.daemon = True
        thread.start()
    for thread in threads:
        thread.join()
    _again(booted, confs, records, one_host)


def _records() -> list:
    from agentctl_core.hosts import fleet

    try:
        return fleet.records(max_age=math.inf, wait=0)
    except Exception:
        return []


def _again(booted, confs: list, before: list, one_host: Callable) -> None:
    records = _records()
    for position, conf in enumerate(confs):
        how = {"paths": booted.paths, "config": booted.config}
        asked = listing.sockets_for(conf, records=before, **how)
        if listing.sockets_for(conf, records=records, **how) != asked:
            before[:] = records
            one_host(position, conf)


def read_all(booted, *, fresh: bool = False) -> dict:
    """One pass in memory, shaped as `rundir.cached_state` gives it."""
    found: dict[str, dict] = {}
    lock = threading.Lock()

    def keep(name: str, data: dict) -> None:
        with lock:
            found[name] = data

    fetch_all(booted, keep, fresh=fresh)
    fleet = {"agents": [], "groups": [], **found.pop("fleet.json", {})}
    hosts = [found[n] for n in sorted(found, key=lambda n: int(n[6:-5]))]
    return {"hosts": hosts, "fleet": fleet, "mode": dict(rundir.MODE), "run": {}}


# ---- the first screen comes from the last run ------------------------------------------------


def last_dir(paths):
    return settings.cache_dir(paths) / "last"


def save_last(paths, run: rundir.Run) -> None:
    target = last_dir(paths)
    try:
        for directory in (settings.cache_dir(paths), target):
            settings.private_dir(directory)
        rundir.write_json(target / "fleet.json", run.fleet())
        rundir.write_json(target / "hosts.json", {"hosts": run.hosts()})
    except OSError:
        pass


def seed_from_last(booted, run: rundir.Run) -> None:
    """Every machine of the inventory with what the last run knew of it, marked as asked."""
    from agentctl_core.hosts import inventory

    target = last_dir(booted.paths)
    known = {h.get("host"): h for h in rundir.read_json(target / "hosts.json").get("hosts", [])}
    for position, conf in enumerate(inventory.hosts(booted.config)):
        old = known.get(conf.name, {})
        data = {"sessions": [], "sockets": [], "error": "", **old, **host_head(conf, position)}
        data.update(status="off" if conf.mode == "off" else "asked", asked_at=0.0)
        run.write(f"hosts/{position}.json", data)
    fleet = rundir.read_json(target / "fleet.json")
    if fleet:
        run.write("fleet.json", {**fleet, "asked_at": 0.0})


# ---- the fetcher of an open picker -----------------------------------------------------------


def notify_fzf() -> None:
    rundir.post_fzf(f"transform:{rundir.CALLBACK} refreshed")


def keep_fresh(booted, run: rundir.Run, refresh_s: float) -> None:
    """Read all, wait until `refresh_s` has passed or the file `wanted` appears, and again. Ends
    when the picker is gone; one that was killed leaves fzf and the run directory to this."""
    parent, picker = os.getppid(), run.read("run.json").get("pid")

    def open_still() -> bool:
        return os.getppid() == parent and _alive(picker) and run.path.is_dir()

    def write(name: str, data: dict) -> None:
        try:
            data = keep_rows(run.read(name), data)
            if run.put(name, data):
                notify_fzf()
        except OSError:
            pass  # the picker closed and removed the directory while this was being read

    fresh = False
    while open_still():
        fetch_all(booted, write, fresh=fresh)
        if open_still():
            save_last(booted.paths, run)
        until = time.monotonic() + refresh_s
        wanted = run.path / "wanted"
        fresh = False
        while time.monotonic() < until and open_still():
            if wanted.exists():
                wanted.unlink(missing_ok=True)
                fresh = True
                break
            time.sleep(POLL_WANTED_S)
    rundir.post_fzf("abort")
    run.remove()


def _alive(pid: object) -> bool:
    try:
        os.kill(pid, 0)
    except (OSError, TypeError):
        return False
    return True


def cmd_fetch(booted) -> int:
    run = rundir.opened()
    keep_fresh(booted, run, float(run.read("run.json").get("refresh_s", 20)))
    return 0
