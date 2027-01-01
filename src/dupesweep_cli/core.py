"""Find duplicate files by content. Only ``delete_duplicates`` and ``move_duplicates`` remove any."""

from __future__ import annotations

import fnmatch
import hashlib
import os
import shutil
import stat
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

#: Version-control internals are never scanned: removing "duplicates" corrupts them.
VCS_DIRS = frozenset({".git", ".hg", ".svn"})
#: macOS folders that look like single files; their insides must stay intact.
BUNDLE_SUFFIXES = (".app", ".photoslibrary", ".musiclibrary", ".tvlibrary", ".fcpbundle")
KEEP_STRATEGIES = ("oldest", "newest", "shortest-path")
PARTIAL_BYTES = 64 * 1024
CHUNK_BYTES = 1024 * 1024


@dataclass(frozen=True)
class FileInfo:
    path: str
    size: int
    mtime_ns: int
    links: int


@dataclass
class Group:
    size: int
    sha256: str
    keep: FileInfo
    duplicates: list[FileInfo]  # safe to delete
    linked: list[FileInfo] = field(default_factory=list)  # hard-linked: deleting frees nothing

    @property
    def reclaimable(self) -> int:
        return self.size * len(self.duplicates)


@dataclass
class Report:
    files_scanned: int
    groups: list[Group]
    errors: list[tuple[str, str]]

    @property
    def reclaimable(self) -> int:
        return sum(group.reclaimable for group in self.groups)


def _is_link(path: str) -> bool:
    """True for symlinks and for Windows directory junctions."""
    if os.path.islink(path):
        return True
    if os.name != "nt":
        return False
    try:
        tag = os.lstat(path).st_reparse_tag
    except OSError:
        return False
    return tag == stat.IO_REPARSE_TAG_MOUNT_POINT


def _excluded(path: str, name: str, patterns) -> bool:
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(path, p) for p in patterns)


def find_files(
    roots,
    *,
    min_size: int = 1,
    extensions: frozenset[str] = frozenset(),
    exclude=(),
    hidden: bool = False,
    follow_symlinks: bool = False,
):
    """Return ``(files, errors)``, listing each file once however many ways it is reached."""
    files: dict[object, FileInfo] = {}
    errors: list[tuple[str, str]] = []
    visited_dirs: set[tuple[int, int]] = set()

    def failed(error: OSError) -> None:
        errors.append((str(error.filename), error.strerror or str(error)))

    def consider(path: str) -> None:
        if extensions and os.path.splitext(path)[1].lower() not in extensions:
            return
        if not follow_symlinks and os.path.islink(path):
            return
        if follow_symlinks:
            path = os.path.realpath(path)
        try:
            info = os.stat(path)  # not DirEntry.stat(): Windows leaves inode fields empty
        except OSError as error:
            failed(error)
            return
        if not stat.S_ISREG(info.st_mode) or info.st_size < min_size:
            return
        key = (info.st_dev, info.st_ino) if info.st_ino else os.path.realpath(path)
        found = FileInfo(path, info.st_size, info.st_mtime_ns, info.st_nlink)
        if key not in files or path < files[key].path:
            files[key] = found

    def wanted_dir(path: str, name: str) -> bool:
        if name in VCS_DIRS or name.lower().endswith(BUNDLE_SUFFIXES):
            return False
        if not hidden and name.startswith("."):
            return False
        if _excluded(path, name, exclude):
            return False
        if not _is_link(path):
            return True
        return follow_symlinks

    for root in map(os.fspath, roots):
        if os.path.isfile(root):
            consider(root)
            continue
        for here, dirs, names in os.walk(root, onerror=failed, followlinks=follow_symlinks):
            if follow_symlinks:
                try:
                    info = os.stat(here)
                except OSError as error:
                    failed(error)
                    dirs[:] = []
                    continue
                if (info.st_dev, info.st_ino) in visited_dirs:  # link cycle or repeat
                    dirs[:] = []
                    continue
                visited_dirs.add((info.st_dev, info.st_ino))
            dirs[:] = sorted(d for d in dirs if wanted_dir(os.path.join(here, d), d))
            for name in sorted(names):
                path = os.path.join(here, name)
                if (hidden or not name.startswith(".")) and not _excluded(path, name, exclude):
                    consider(path)
    return sorted(files.values(), key=lambda f: f.path), errors


def hash_file(path: str) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(CHUNK_BYTES):
            digest.update(chunk)
    return digest.hexdigest()


def partial_hash(path: str, size: int) -> str:
    """Hash the first and last blocks: a cheap way to tell most files apart."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        digest.update(handle.read(PARTIAL_BYTES))
        if size > PARTIAL_BYTES:
            handle.seek(max(PARTIAL_BYTES, size - PARTIAL_BYTES))
            digest.update(handle.read(PARTIAL_BYTES))
    return digest.hexdigest()


def _split(files, key, errors) -> list[tuple[object, list[FileInfo]]]:
    """Group files by ``key(file)``, dropping unreadable files and groups of one."""
    buckets = defaultdict(list)
    for item in files:
        try:
            buckets[key(item)].append(item)
        except OSError as error:
            errors.append((item.path, error.strerror or str(error)))
    return [(k, v) for k, v in buckets.items() if len(v) > 1]


def choose_keeper(files, strategy: str) -> FileInfo:
    def depth(item: FileInfo):
        return len(Path(item.path).parts), len(item.path), item.path

    if strategy == "oldest":
        return min(files, key=lambda f: (f.mtime_ns, depth(f)))
    if strategy == "newest":
        return min(files, key=lambda f: (-f.mtime_ns, depth(f)))
    if strategy == "shortest-path":
        return min(files, key=depth)
    raise ValueError(f"unknown keep strategy: {strategy}")


def find_duplicates(roots, *, keep: str = "oldest", **filters) -> Report:
    """Size, then partial hash, then full SHA-256."""
    files, errors = find_files(roots, **filters)
    groups = []
    for size, same_size in _split(files, lambda f: f.size, errors):
        for _, same_ends in _split(same_size, lambda f: partial_hash(f.path, f.size), errors):
            for digest, same in _split(same_ends, lambda f: hash_file(f.path), errors):
                keeper = choose_keeper(same, keep)
                others = [f for f in same if f != keeper]
                groups.append(
                    Group(
                        size,
                        digest,
                        keeper,
                        [f for f in others if f.links <= 1],
                        [f for f in others if f.links > 1],
                    )
                )
    groups.sort(key=lambda g: (-g.reclaimable, g.keep.path))
    return Report(len(files), groups, errors)


def unsafe_root(path) -> str | None:
    """Explain why deleting under ``path`` is refused, or return None."""
    real = Path(path).resolve()
    if real == Path(real.anchor):
        return "it is a filesystem root"
    if VCS_DIRS & set(real.parts):
        return "it is inside version-control data"
    if any(part.lower().endswith(BUNDLE_SUFFIXES) for part in real.parts):
        return "it is inside an application or media library bundle"
    return None


def _verify(path: str, digest: str) -> str | None:
    """Return why ``path`` no longer matches the scan, or None if it does."""
    if not stat.S_ISREG(os.lstat(path).st_mode):
        return "no longer a regular file"
    return None if hash_file(path) == digest else "changed since the scan"


def delete_duplicates(groups):
    """Delete each group's duplicates, re-checking contents first.

    Returns ``(deleted, errors)``. Nothing in a group is removed unless the file
    being kept is still there with the same contents.
    """
    deleted: list[FileInfo] = []
    errors: list[tuple[str, str]] = []
    for group in groups:
        if not group.duplicates:
            continue
        try:
            problem = _verify(group.keep.path, group.sha256)
        except OSError as error:
            problem = error.strerror or str(error)
        if problem:
            errors.append((group.keep.path, f"kept file: {problem}; group left alone"))
            continue
        for item in group.duplicates:
            try:
                problem = _verify(item.path, group.sha256)
                if not problem and os.path.samefile(item.path, group.keep.path):
                    problem = "is the same file as the one being kept"
                if problem:
                    errors.append((item.path, problem))
                    continue
                os.remove(item.path)
            except OSError as error:
                errors.append((item.path, error.strerror or str(error)))
            else:
                deleted.append(item)
    return deleted, errors


def move_destination(destination, path: str) -> Path:
    """Where ``path`` lands under ``destination``, mirroring its full path.

    Mirroring the absolute path (without its anchor or drive colon) keeps
    the original folder layout, so duplicates from different scanned roots
    cannot collide and each file can be put back where it came from.
    """
    source = Path(path).resolve()
    parts = [part.rstrip(":") for part in source.parts if part not in (source.anchor, "")]
    return Path(destination).joinpath(*parts)


def move_duplicates(groups, destination):
    """Move each group's duplicates under ``destination``, re-checking contents first.

    Returns ``(moved, errors)`` where ``moved`` is a list of
    ``(FileInfo, destination_path)`` pairs. An existing destination file is
    never overwritten: that duplicate is left where it is and reported.
    Nothing in a group is moved unless the file being kept is still there
    with the same contents.
    """
    moved: list[tuple[FileInfo, str]] = []
    errors: list[tuple[str, str]] = []
    for group in groups:
        if not group.duplicates:
            continue
        try:
            problem = _verify(group.keep.path, group.sha256)
        except OSError as error:
            problem = error.strerror or str(error)
        if problem:
            errors.append((group.keep.path, f"kept file: {problem}; group left alone"))
            continue
        for item in group.duplicates:
            target = move_destination(destination, item.path)
            try:
                problem = _verify(item.path, group.sha256)
                if not problem and os.path.samefile(item.path, group.keep.path):
                    problem = "is the same file as the one being kept"
                if not problem and (target.exists() or target.is_symlink()):
                    problem = f"destination already exists: {target}"
                if problem:
                    errors.append((item.path, problem))
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                if target.exists() or target.is_symlink():
                    errors.append((item.path, f"destination already exists: {target}"))
                    continue
                shutil.move(item.path, target)
            except OSError as error:
                errors.append((item.path, error.strerror or str(error)))
            else:
                moved.append((item, str(target)))
    return moved, errors
