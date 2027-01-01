"""Argument handling, output and the delete confirmation."""

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from dupesweep_cli import __version__, cli


@pytest.fixture
def pair(tree):
    return tree("old.txt", mtime=1_000), tree("new.txt", mtime=2_000)


def test_default_run_is_read_only(pair, capsys):
    assert cli.main(["."]) == 0
    out = capsys.readouterr().out
    assert all(f.exists() for f in pair)
    assert "keep  " in out and "dup   " in out and "Nothing was deleted" in out
    assert "12 B reclaimable" in out


@pytest.mark.parametrize("reply", ["", "\n", "n\n", "nope\n"])
def test_delete_without_a_yes_deletes_nothing(pair, answer, capsys, reply):
    answer(reply)
    assert cli.main([".", "--delete"]) == 1
    assert all(f.exists() for f in pair)
    assert "nothing was deleted" in capsys.readouterr().err


def test_delete_after_confirmation(pair, answer, capsys):
    old, new = pair
    answer("y\n")
    assert cli.main([".", "--delete"]) == 0
    assert old.exists() and not new.exists()
    assert "freed 12 B" in capsys.readouterr().out


def test_delete_yes_and_keep_newest(pair, capsys):
    old, new = pair
    assert cli.main([".", "--delete", "--yes", "--keep", "newest"]) == 0
    assert new.exists() and not old.exists()
    assert "[y/N]" not in capsys.readouterr().err


def test_json(pair, capsys):
    cli.main([".", "--json"])
    data = json.loads(capsys.readouterr().out)
    assert data["files_scanned"] == 2 and data["reclaimable_bytes"] == 12
    assert data["groups"][0]["keep"].endswith("old.txt")
    assert data["deleted"] == [] and len(data["groups"][0]["sha256"]) == 64


def test_json_delete_shows_listing_before_asking(pair, answer, capsys):
    answer("y\n")
    cli.main([".", "--json", "--delete"])
    captured = capsys.readouterr()
    assert "keep  " in captured.err
    assert json.loads(captured.out)["freed_bytes"] == 12


def test_no_duplicates(tree, capsys):
    tree("a")
    assert cli.main([".", "--delete"]) == 0
    assert "0 duplicate sets" in capsys.readouterr().out


def test_missing_path_is_an_error(tree, capsys):
    assert cli.main(["nope"]) == 2
    assert "no such file" in capsys.readouterr().err


@pytest.mark.parametrize(
    "argv", [["--yes"], ["--delete", "--follow-symlinks"]], ids=["yes-alone", "delete-follow"]
)
def test_risky_or_meaningless_combinations_are_rejected(pair, argv):
    assert cli.main([".", *argv]) == 2
    assert all(f.exists() for f in pair)


def test_delete_refused_inside_version_control(tree, capsys):
    files = [tree(".git/a"), tree(".git/b")]
    assert cli.main([".git", "--delete", "--yes"]) == 2
    assert all(f.exists() for f in files)
    assert "version-control" in capsys.readouterr().err


def test_ext_and_min_size_options(tree, capsys):
    tree("a.jpg")
    tree("b.jpg")
    tree("c.png")
    tree("d.png")
    cli.main([".", "--ext", "jpg", "--json"])
    assert json.loads(capsys.readouterr().out)["files_scanned"] == 2
    cli.main([".", "--ext", ".JPG,png", "--json"])
    assert json.loads(capsys.readouterr().out)["files_scanned"] == 4
    cli.main([".", "--min-size", "1K", "--json"])
    assert json.loads(capsys.readouterr().out)["files_scanned"] == 0


@pytest.mark.parametrize(
    "text, expected",
    [("0", 0), ("500", 500), ("10k", 10240), ("10KB", 10240), ("1.5M", 1572864),
     ("2GiB", 2 * 1024**3)],
)
def test_parse_size(text, expected):
    assert cli.parse_size(text) == expected


@pytest.mark.parametrize("text", ["", "-1", "ten", "5X"])
def test_parse_size_rejects(text):
    with pytest.raises(argparse.ArgumentTypeError):
        cli.parse_size(text)


@pytest.mark.parametrize(
    "size, text", [(5, "5 B"), (1536, "1.5 KB"), (3 * 1024**3, "3.0 GB")]
)
def test_human(size, text):
    assert cli.human(size) == text


def test_control_characters_are_not_printed():
    assert cli.clean("a\x1b[2J\nb") == "a?[2J?b"


def test_bad_keep_value(tree):
    with pytest.raises(SystemExit) as stop:
        cli.main([".", "--keep", "random"])
    assert stop.value.code == 2


def test_module_entry_point():
    source = Path(__file__).resolve().parents[1] / "src"
    result = subprocess.run(
        [sys.executable, "-m", "dupesweep_cli", "--version"],
        env={**os.environ, "PYTHONPATH": str(source)},
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    assert __version__ in result.stdout



def test_move_to_after_confirmation(tree, answer, capsys, tmp_path):
    old = tree("scan/old.txt", mtime=1_000)
    new = tree("scan/new.txt", mtime=2_000)
    aside = tmp_path / "aside"
    answer("y\n")
    assert cli.main(["scan", "--move-to", str(aside)]) == 0
    assert old.exists() and not new.exists()
    landed = list(aside.rglob("new.txt"))
    assert len(landed) == 1 and landed[0].read_bytes() == b"same content"
    assert "Moved 1 file" in capsys.readouterr().out


def test_move_to_without_a_yes_moves_nothing(tree, answer, tmp_path):
    files = [tree("scan/old.txt", mtime=1_000), tree("scan/new.txt", mtime=2_000)]
    answer("n\n")
    assert cli.main(["scan", "--move-to", str(tmp_path / "aside")]) == 1
    assert all(f.exists() for f in files)


def test_move_to_json(tree, capsys, tmp_path):
    tree("scan/old.txt", mtime=1_000)
    tree("scan/new.txt", mtime=2_000)
    aside = tmp_path / "aside"
    assert cli.main(["scan", "--move-to", str(aside), "--yes", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["deleted"] == [] and len(data["moved"]) == 1
    assert data["moved"][0]["from"].endswith("new.txt")
    assert data["moved"][0]["to"].endswith("new.txt")


@pytest.mark.parametrize(
    "argv",
    [
        ["--delete", "--move-to", "aside"],
        ["--move-to", "aside", "--follow-symlinks"],
        ["--move-to", "."],
        ["--move-to", "inside/aside"],
    ],
    ids=["delete-and-move", "move-follow", "move-into-scan", "move-inside-scan"],
)
def test_move_to_rejected_combinations(pair, argv):
    assert cli.main([".", *argv]) == 2
    assert all(f.exists() for f in pair)
