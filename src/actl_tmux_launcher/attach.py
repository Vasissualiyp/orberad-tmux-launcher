"""`actl tmux-launcher attach REF` or `HOST SESSION [WINDOW]`."""

from __future__ import annotations

from actl_tmux_launcher import follow, listing, openers, settings


def target_of(record) -> openers.Target | None:
    """Where an agent runs; None when it has no pane."""
    from agentctl_core.hosts import inventory

    loc = record.tmux
    if loc is None or not loc.pane_id:
        return None
    session = "$" if listing.cell(loc.session, listing.NAME_MAX) != loc.session else loc.session
    return openers.Target(
        record.host,
        record.host == inventory.own(),
        loc.socket,
        session,
        window=loc.window,
        pane=loc.pane_id,
        ref=f"{record.host}/{record.key}",
    )


def _agent_target(ref: str) -> openers.Target:
    from agentctl_core.hosts import fleet, route
    from agentctl_core.kernel.errors import Refused

    record = route.resolve(ref)
    if record.tmux is None:  # the record may be older than the pane: read once
        fleet.records(max_age=0, wait=2)
        record = route.resolve(ref)
    target = target_of(record)
    if target is None:
        raise Refused("unsupported", f"that agent has no tmux pane; use: actl peek {ref}")
    return target


def _place_target(booted, words: list[str]) -> openers.Target:
    from agentctl_core.hosts import fleet, inventory
    from agentctl_core.kernel.errors import Refused
    from agentctl_core.tmux.server import default_server

    host, session, *rest = words
    conf = inventory.get(host)
    if conf is None:
        raise Refused("unsupported", f"{host} is not a machine of this inventory")
    if rest and not rest[0].isdigit():
        raise Refused("bad_request", "WINDOW is the window's number")
    kept = fleet.records(wait=3)  # a far machine's own server is only known from its agents
    sockets = listing.sockets_for(conf, paths=booted.paths, config=booted.config, records=kept)
    tmux_bin = default_server(booted.paths, booted.config).tmux_bin if conf.local else "tmux"
    found = listing.read_host(conf, sockets, tmux_bin=tmux_bin)
    if found["status"] != "ok":
        said = found["error"] or f"tmux is not installed on {host}"
        raise Refused("unsupported", said)
    window = int(rest[0]) if rest else None
    for item in found["sessions"]:
        if item["name"] != session:
            continue
        wanted = [w for w in item["windows"] if window is None or w["index"] == window]
        active = next((w for w in wanted if w["active"]), wanted[0] if wanted else None)
        if active is None:
            break
        name = "$" if item.get("key") else item["name"]
        return openers.Target(
            host, conf.local, item["socket"], name, window=window, pane=active["pane"]
        )
    said = f"{session}:{window}" if rest else session
    raise Refused("bad_request", listing.cell(f"there is no {said} on {host}", 200))


def run(booted, words: list[str], *, here: bool) -> int:
    from agentctl_core.kernel.errors import Refused

    if len(words) > 3:
        raise Refused("bad_request", "give one REF, or HOST SESSION [WINDOW]")
    target = _agent_target(words[0]) if len(words) == 1 else _place_target(booted, words)
    job = follow.job_for(booted, target, here=here)
    return openers.show(job, settings.registered().settings().openers, here=here)
