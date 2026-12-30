"""The two pages as rows, from a filled run directory."""

from __future__ import annotations

import time

import data
from actl_tmux_launcher.ui import agents, base, clean, keys, rundir, tree


def _state(run, **mode):
    run.set_mode(**mode)
    return rundir.cached_state(run)


def _text(rows):
    return [clean.plain(r.text) for r in rows]


def _wide(monkeypatch, columns=200, lines=40):
    monkeypatch.setenv("FZF_COLUMNS", str(columns))
    monkeypatch.setenv("FZF_LINES", str(lines))


def test_shape_decides_where_the_preview_goes():
    assert base.stacked(70, 20) and base.stacked(100, 80)
    assert not base.stacked(120, 40)


def test_the_list_is_as_wide_as_its_place(monkeypatch):
    """Beside a preview of at least 80 columns it has the other half, over it the whole width."""
    for columns, preview, wide in ((160, "auto", 76), (140, "auto", 136), (70, "auto", 66),
                                   (140, "right", 66), (200, "down", 196)):  # fmt: skip
        _wide(monkeypatch, columns)
        monkeypatch.setenv("ACTL_TMUX_LAUNCHER_PREVIEW", preview)
        assert base.list_width() == wide, (columns, preview)


def test_sessions_page(run_dir, monkeypatch):
    _wide(monkeypatch)
    text = _text(tree.tree(_state(run_dir), ""))
    assert text[0].startswith("box1")
    assert "!1" in text[0] and "▶1" in text[0]
    assert "├─ builds  (2 win)  !1 ▶1" in text
    assert "   └─ 0:notes ● ?" in text and "└─ deploy  (1 win)  ?1" in text
    assert "│  └─ 1:docs !" in text
    assert any(t.startswith("box3") for t in text), "adopted sessions of a machine without tmux"
    assert any("└─ 3-0" in t for t in text)
    assert any(t.strip().startswith("does not answer: ") and "box4" in t for t in text)


def test_a_search_keeps_numbers_and_finds_a_state(run_dir, monkeypatch):
    _wide(monkeypatch)
    every = tree.tree(_state(run_dir), "")
    found = tree.tree(_state(run_dir), "needs_permission")
    shop = next(r for r in found if "1:docs" in clean.plain(r.text))
    assert shop.number == next(r.number for r in every if r.token == shop.token)
    assert not any("0:logs" in clean.plain(r.text) for r in found)


def test_idle_machines_are_one_line(run_dir, monkeypatch):
    _wide(monkeypatch)
    run_dir.write("hosts/1.json", data.host("box2"))
    rows = tree.tree(_state(run_dir), "")
    line = next(r for r in rows if "no sessions" in clean.plain(r.text))
    assert run_dir.row(line.token) == {"type": "idle", "hosts": ["box2"]}


def test_tmux_missing_is_said_with_the_name(run_dir):
    run_dir.write("hosts/1.json", data.host("box2", status="no_tmux"))
    assert any("tmux is not installed on box2" in t for t in _text(tree.tree(_state(run_dir), "")))


def test_agents_page_order_filters_and_new_row(run_dir, monkeypatch):
    _wide(monkeypatch)
    rows = tree.tree(_state(run_dir, page="agents"), "")
    text = _text(rows)
    assert "may I open the rack" not in text[0] and "open the rack" in text[0]
    assert "+ new agent" in clean.plain([r for r in rows if r.token][-1].text)
    assert not any("check one job" in t for t in text), "subagents only with alt-m"
    everything = _text(tree.tree(_state(run_dir, page="agents", all=True), ""))
    assert any("⤷" in t and "check one job" in t for t in everything)
    needing = _text(tree.tree(_state(run_dir, page="agents", all=False, attention=True), ""))
    assert not any("+ new agent" in t for t in needing)
    assert len([t for t in needing if "box4" not in t]) == 3


def test_columns_line_up_and_fit(run_dir, monkeypatch):
    for columns, lines in ((200, 40), (100, 30), (60, 30)):
        _wide(monkeypatch, columns, lines)
        rows = tree.tree(_state(run_dir, page="agents", all=True), "")
        shown = [clean.plain(r.text) for r in rows if r.token.startswith("a-")]
        for bar in (0, 1):
            places = {[i for i, c in enumerate(t) if c == "│"][bar] for t in shown}
            assert len(places) == 1
        assert max(clean.width(t) for t in shown) <= base.list_width()


def test_by_group_and_folding(run_dir, capsys, monkeypatch):
    _wide(monkeypatch)
    state = _state(run_dir, page="agents", by_group=True)
    text = _text(tree.tree(state, ""))
    assert text[0].startswith("── Builds ──") and "▶1" in text[0]
    header = next(r for r in tree.tree(state, "") if "Deploy" in clean.plain(r.text))
    keys.cmd_group_fold(run_dir, header.token)
    assert capsys.readouterr().out.startswith("reload(")
    text = _text(tree.tree(rundir.cached_state(run_dir), ""))
    assert any("Deploy" in t and "3 hidden" in t for t in text)
    # a search shows its matches whatever is folded
    assert any(
        "notes go in first" in t for t in _text(tree.tree(rundir.cached_state(run_dir), "notes"))
    )


def test_only_new_and_the_header(run_dir):
    state = _state(run_dir, page="agents", looked=data.T - 10)
    assert "new since" in agents.agents_header(state)
    state = _state(run_dir, page="agents", looked=data.T + 10, new=True)
    assert [r for r in tree.tree(state, "") if r.token.startswith("a-")] == []
    assert "new since" not in agents.agents_header(state)


def test_tokens_do_not_change_with_a_new_reading(run_dir):
    before = [r.token for r in tree.tree(_state(run_dir, page="agents"), "")]
    run_dir.write("fleet.json", {**data.fleet(), "asked_at": data.T + 5})
    assert [r.token for r in tree.tree(_state(run_dir, page="agents"), "")] == before


def test_an_older_reading_does_not_undo_a_change(run_dir):
    ref = "box1/fake-ddddd"
    run_dir.write("fleet.json", {**data.fleet(), "asked_at": 0.0})
    started = time.time() - 10
    rundir.patch_cached(run_dir, ref, lambda a: a.update(word="done"))
    assert not run_dir.put("fleet.json", {**data.fleet(), "asked_at": started})
    word = next(a["word"] for a in run_dir.fleet()["agents"] if a["ref"] == ref)
    assert word == "done"


def test_glyphs_are_the_ones_core_prints(home):
    import json
    import subprocess
    import sys

    out = subprocess.run(
        [sys.executable, "-P", "-m", "agentctl_core", "--json", "symbols"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    found = json.loads(out)
    symbols = found.get("symbols") or found["data"]["symbols"]
    assert {s["state"]: s["glyph"] for s in symbols} == base.BADGES


def test_the_first_screen_is_already_searched(run_dir):
    from actl_tmux_launcher import picker

    picker.first_screen(run_dir, "notes")
    shown = (run_dir.path / "initial").read_text()
    assert "notes" in shown and "builds" not in shown


def test_the_last_run_is_the_first_screen(run_dir, isolated, tmp_path):
    """What the last run knew is shown again, marked as asked, and any reading replaces it."""
    from agentctl_core.testing.plugins import boot_with

    from actl_tmux_launcher import collect

    booted = boot_with(data.REPO, home=isolated)
    collect.save_last(booted.paths, run_dir)
    (tmp_path / "next" / "hosts").mkdir(parents=True)
    new = rundir.Run(tmp_path / "next")
    collect.seed_from_last(booted, new)
    (box1,) = new.hosts()
    assert box1["status"] == "asked" and box1["sessions"][0]["name"] == "builds"
    assert new.fleet()["agents"] == data.agents()
    assert new.put("hosts/0.json", data.host("box1", asked_at=1.0))
    assert new.put("fleet.json", {**data.fleet(), "agents": [], "asked_at": 1.0})


def test_machines_without_a_colour_get_different_ones():
    from agentctl_core.hosts.inventory import HostConf

    from actl_tmux_launcher.collect import host_colour

    confs = [HostConf(name=f"box{n}") for n in range(8)]
    assert len({host_colour(c, n) for n, c in enumerate(confs)}) == 8
    assert host_colour(HostConf(name="box1", colour=33), 5) == 33


def test_age_counts_from_the_last_sign_of_life(run_dir, monkeypatch):
    _wide(monkeypatch)
    late = data.agent("box1/fake-ggggg", "sift", "working", since_at=1.0, last=time.time() - 130)
    run_dir.write("fleet.json", {**data.fleet(), "agents": [late]})
    (text, *_) = _text(tree.tree(_state(run_dir, page="agents"), ""))
    assert " 2m " in text


def test_groups_with_the_other_filters(run_dir, monkeypatch):
    _wide(monkeypatch)
    rows = tree.tree(_state(run_dir, page="agents", by_group=True, all=True), "")
    assert any("check one job" in t for t in _text(rows))
    headers = [r for r in rows if r.token.startswith("g-")]
    assert [h.number for h in headers] == [None, None]
    numbers = [r.number for r in rows if r.token.startswith(("a-", "n-"))]
    assert numbers == list(range(1, len(numbers) + 1)), "a header takes no number"
    needing = _text(tree.tree(_state(run_dir, all=False, attention=True), ""))
    assert not any("Builds" in t for t in needing), "no header without an agent under it"
