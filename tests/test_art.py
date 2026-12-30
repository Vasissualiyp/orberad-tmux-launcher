from __future__ import annotations

from orberad_tmux_launcher import art
from orberad_tmux_launcher.ui import clean


def test_the_default_names_the_machine():
    drawn = clean.plain(art.drawing({}, "box1", 114)).split("\n")
    assert len(drawn) <= 5 and all(clean.width(line) <= 40 for line in drawn)
    assert "box1" in drawn[1]


def test_own_drawings(tmp_path):
    path = tmp_path / "art.toml"
    text = " \\u001b[1m[::]\\u001b[0m\\u001b]52;c;aGk=\\u0007\n box1\n"
    path.write_text(f'[box1]\ncolour = 33\ntext = """\n{text}"""\n')
    drawings, problem = art.load(path)
    assert problem == ""
    drawn = art.drawing(drawings, "box1", 114)
    assert "38;5;33m" in drawn and "[::]" in drawn and "\x1b]" not in drawn
    assert clean.plain(drawn).split("\n") == [" [::]", " box1"]
    assert "box2" in art.drawing(drawings, "box2", 114)


def test_limits_and_broken_files(tmp_path):
    path = tmp_path / "art.toml"
    path.write_text("[box1]\ntext = '''\n" + ("x" * 200 + "\n") * 50 + "'''\n")
    lines = clean.plain(art.drawing(art.load(path)[0], "box1", 1)).split("\n")
    assert len(lines) == 30 and max(map(clean.width, lines)) == 80
    path.write_text("not toml [")
    assert art.load(path) == ({}, "the art file is not TOML")
    path.write_text("#" * (300 * 1024))
    assert art.load(path)[1] == "the art file is over 256 KB"
    assert art.load(tmp_path / "none.toml") == ({}, "")


def test_the_command_and_the_doctor(world):
    done = world.orberad("tmux-launcher", "art")
    assert (
        done.returncode == 0 and "box1" in done.stdout and "tmux-launcher-art.toml" in done.stdout
    )
    assert world.orberad("tmux-launcher", "art", "box9").returncode == 1
    path = world.home / "config" / "tmux-launcher-art.toml"
    if path.parent.is_dir():
        path.write_text("nope [")
        out = world.orberad("doctor").stdout
        assert "tmux-launcher" in out and "the art file is not TOML" in out
