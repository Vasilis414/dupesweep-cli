import io
import os

import pytest


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Create files in a temporary working directory: tree("a/b.txt", b"data", mtime=1)."""
    monkeypatch.chdir(tmp_path)

    def create(name, data=b"same content", mtime=None):
        path = tmp_path / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        if mtime is not None:
            os.utime(path, (mtime, mtime))
        return path

    return create


@pytest.fixture
def answer(monkeypatch):
    return lambda text: monkeypatch.setattr("sys.stdin", io.StringIO(text))


def can_symlink(tmp_path) -> bool:
    try:
        (tmp_path / "probe").symlink_to(tmp_path)
    except (OSError, NotImplementedError):
        return False
    (tmp_path / "probe").unlink()
    return True


@pytest.fixture
def symlinks(tmp_path):
    if not can_symlink(tmp_path):
        pytest.skip("symlinks are not available")
