"""On a real server: the web saves the four harmless settings and refuses the others."""

from __future__ import annotations

import pytest
from agentctl_core.testing import web
from agentctl_core.testing.plugins import home_with

import data
from actl_tmux_launcher import settings

FILE_ONLY = {
    "commands": [],
    "openers": ["command"],
    "open_command": ["/bin/false", "{attach}"],
    "art_file": "/srv/art.toml",
    "model": {"url": "http://192.0.2.7", "model": "m", "allow_http": True},
}


def test_every_file_only_setting_is_named():
    marked = {n for n, rule in settings.SCHEMA["properties"].items() if rule.get("x-file-only")}
    assert marked == set(FILE_ONLY)


@pytest.fixture
def session(isolated):
    home_with(data.REPO, isolated)
    with web.ServerProcess(env={"ACTL_HOME": str(isolated)}) as server:
        yield web.pair(server.url, server.pair_link)


def post(session, values):
    rev = session.get("/api/settings").json()["rev"]
    body = {"owner": "tmux-launcher", "values": values, "expect_rev": rev}
    return session.post("/api/settings", body)


@pytest.mark.parametrize("name", sorted(FILE_ONLY))
def test_the_web_cannot_write_it(session, name):
    refused = post(session, {name: FILE_ONLY[name]})
    assert refused.status == 400, refused.body
    assert "bad_request" in refused.body.decode(), refused.body


def test_a_harmless_one_is_saved(session):
    saved = post(session, {"refresh_s": 30, "start_page": "agents"})
    assert saved.status == 200, saved.body
    values = session.get("/api/settings").json()["values"]["tmux-launcher"]
    assert values["refresh_s"] == 30 and values["start_page"] == "agents"
