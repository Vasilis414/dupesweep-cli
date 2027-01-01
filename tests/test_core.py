"""Finding duplicates."""

import os

import pytest

from dupesweep_cli import core


def paths(items):
    return sorted(os.path.relpath(f.path).replace(os.sep, "/") for f in items)


def only_group(report):
    (group,) = report.groups
    return group


def test_identical_files_form_a_group(tree):
    tree("a.txt")
    tree("sub/b.txt")
    tree("c.txt", b"different!!!")
    report = core.find_duplicates(["."])
    group = only_group(report)
    assert report.files_scanned == 3
    assert paths([group.keep, *group.duplicates]) == ["a.txt", "sub/b.txt"]
    assert report.reclaimable == len(b"same content")


@pytest.mark.parametrize("position", [0, 100_000, 199_999])
def test_same_size_files_differing_anywhere_are_not_duplicates(tree, position):
    base = bytearray(200_000)
    tree("a.bin", bytes(base))
    base[position] = 1
    tree("b.bin", bytes(base))
    assert core.find_duplicates(["."]).groups == []


def test_full_hash_only_runs_on_partial_matches(tree, monkeypatch):
    tree("a.bin", b"x" * 10)
    tree("b.bin", b"y" * 10)
    tree("c.bin", b"z" * 11)
    monkeypatch.setattr(core, "hash_file", lambda path: pytest.fail("full hash not needed"))
    assert core.find_duplicates(["."]).groups == []


def test_empty_files_are_ignored_by_default(tree):
    tree("a", b"")
    tree("b", b"")
    assert core.find_duplicates(["."]).groups == []
    assert len(core.find_duplicates(["."], min_size=0).groups) == 1


def test_min_size(tree):
    tree("a")
    tree("b")
    assert core.find_duplicates(["."], min_size=100).groups == []


def test_extension_filter_ignores_case(tree):
    tree("a.JPG")
    tree("b.jpg")
    tree("c.txt")
    group = only_group(core.find_duplicates(["."], extensions=frozenset({".jpg"})))
    assert paths([group.keep, *group.duplicates]) == ["a.JPG", "b.jpg"]


def test_exclude_glob(tree):
    tree("a")
    tree("node_modules/b")
    assert core.find_duplicates(["."], exclude=("node_modules",)).files_scanned == 1


def test_hidden_entries_need_opt_in(tree):
    tree("a")
    tree(".cache/b")
    tree(".c")
    assert core.find_duplicates(["."]).files_scanned == 1
    assert core.find_duplicates(["."], hidden=True).files_scanned == 3


def test_version_control_data_is_never_scanned(tree):
    tree("a")
    tree(".git/objects/b")
    assert core.find_duplicates(["."], hidden=True).files_scanned == 1


@pytest.mark.parametrize("bundle", ["Photos Library.photoslibrary", "Tool.app"])
def test_library_bundles_are_left_intact(tree, bundle):
    tree("a")
    tree(f"{bundle}/inner/b")
    assert core.find_duplicates(["."], hidden=True).files_scanned == 1
    assert "bundle" in core.unsafe_root(f"{bundle}/inner")


def test_overlapping_roots_do_not_duplicate_a_file(tree):
    tree("sub/a")
    report = core.find_duplicates([".", "sub", "sub/a"])
    assert report.files_scanned == 1 and report.groups == []


def test_hard_links_are_one_file(tree):
    first = tree("a")
    os.link(first, first.with_name("b"))
    assert core.find_duplicates(["."]).groups == []


def test_hard_linked_copy_is_not_counted_as_reclaimable(tree):
    tree("keep", mtime=1)
    other = tree("other", mtime=2)
    os.link(other, other.with_name("other-link"))
    group = only_group(core.find_duplicates(["."]))
    assert group.duplicates == [] and len(group.linked) == 1 and group.reclaimable == 0


def test_symlinks_are_not_followed_by_default(tree, symlinks, tmp_path):
    tree("real/a")
    tree("outside/b")
    os.symlink(tmp_path / "outside", "real/dirlink", target_is_directory=True)
    os.symlink(tmp_path / "real" / "a", "real/filelink")
    assert core.find_duplicates(["real"]).files_scanned == 1
    assert core.find_duplicates(["real"], follow_symlinks=True).files_scanned == 2


def test_symlink_cycles_end(tree, symlinks, tmp_path):
    tree("d/a")
    os.symlink(tmp_path / "d", "d/loop", target_is_directory=True)
    assert core.find_duplicates(["d"], follow_symlinks=True).files_scanned == 1


@pytest.mark.parametrize(
    "strategy, kept",
    [("oldest", "deep/er/old"), ("newest", "deeper/new"), ("shortest-path", "z")],
)
def test_keep_strategies(tree, strategy, kept):
    tree("deep/er/old", mtime=1_000)
    tree("z", mtime=2_000)
    tree("deeper/new", mtime=3_000)
    group = only_group(core.find_duplicates(["."], keep=strategy))
    assert paths([group.keep]) == [kept]
    assert len(group.duplicates) == 2


def test_groups_sorted_by_reclaimable_space(tree):
    tree("small1", b"ab")
    tree("small2", b"ab")
    tree("big1", b"x" * 500)
    tree("big2", b"x" * 500)
    assert [g.size for g in core.find_duplicates(["."]).groups] == [500, 2]


def test_unreadable_file_is_reported(tree, monkeypatch):
    tree("a")
    tree("b")

    def deny(path, size):
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(core, "partial_hash", deny)
    report = core.find_duplicates(["."])
    assert report.groups == [] and len(report.errors) == 2


def test_scan_never_modifies(tree):
    files = [tree("a"), tree("b")]
    core.find_duplicates(["."])
    assert all(f.exists() for f in files)


def test_delete_rechecks_the_duplicate(tree):
    tree("a", mtime=1)
    copy = tree("b", mtime=2)
    report = core.find_duplicates(["."])
    copy.write_bytes(b"edited since!")
    deleted, errors = core.delete_duplicates(report.groups)
    assert deleted == [] and copy.exists() and "changed" in errors[0][1]


@pytest.mark.parametrize("damage", ["edit", "remove"])
def test_delete_leaves_group_alone_if_keeper_is_gone_or_changed(tree, damage):
    keeper = tree("a", mtime=1)
    copy = tree("b", mtime=2)
    report = core.find_duplicates(["."])
    keeper.unlink() if damage == "remove" else keeper.write_bytes(b"new text")
    deleted, errors = core.delete_duplicates(report.groups)
    assert deleted == [] and copy.exists() and len(errors) == 1


@pytest.mark.parametrize("root", [os.path.abspath(os.sep), "repo/.git/objects"])
def test_dangerous_delete_roots(root):
    assert core.unsafe_root(root)


def test_move_keeps_layout_and_never_overwrites(tree, tmp_path):
    tree("a", mtime=1)
    copy = tree("sub/b", mtime=2)
    report = core.find_duplicates(["."])
    destination = tmp_path / "aside"
    moved, errors = core.move_duplicates(report.groups, destination)
    assert errors == [] and len(moved) == 1
    target = destination.joinpath(*copy.resolve().parts[1:])
    assert moved[0][1] == str(target)
    assert target.read_bytes() == b"same content" and not copy.exists()

    # A second duplicate landing on an existing destination is left alone.
    again = tree("sub/b", mtime=2)
    report = core.find_duplicates(["."])
    moved, errors = core.move_duplicates(report.groups, destination)
    assert moved == [] and again.exists()
    assert "already exists" in errors[0][1]
    assert target.read_bytes() == b"same content"


def test_move_rechecks_the_duplicate(tree, tmp_path):
    tree("a", mtime=1)
    copy = tree("b", mtime=2)
    report = core.find_duplicates(["."])
    copy.write_bytes(b"edited since!")
    moved, errors = core.move_duplicates(report.groups, tmp_path / "aside")
    assert moved == [] and copy.exists() and "changed" in errors[0][1]
