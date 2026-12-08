"""Phase 1 tests: path safety and basic tool behaviour (no Docker required)."""

from __future__ import annotations

import os

import pytest

from factory.tools import PathEscapeError, Workspace, resolve_in_workspace


@pytest.fixture()
def workspace(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    (root / "src").mkdir()
    (root / "src" / "app.py").write_text("print('hi')\n", encoding="utf-8")
    return Workspace(root)


def test_resolve_accepts_nested_relative_path(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    resolved = resolve_in_workspace(root, "src/app.py")
    assert resolved == (root / "src" / "app.py").resolve()


@pytest.mark.parametrize("bad", ["../secret.txt", "../../etc/passwd", "/etc/passwd"])
def test_resolve_rejects_escapes(tmp_path, bad):
    root = tmp_path / "repo"
    root.mkdir()
    with pytest.raises(PathEscapeError):
        resolve_in_workspace(root, bad)


def test_resolve_rejects_symlink_escape(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    outside = tmp_path / "outside.txt"
    outside.write_text("secret", encoding="utf-8")
    link = root / "leak"
    try:
        os.symlink(outside, link)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available on this platform")
    with pytest.raises(PathEscapeError):
        resolve_in_workspace(root, "leak")


def test_read_file_returns_contents(workspace):
    result = workspace.read_file("src/app.py")
    assert result.ok
    assert "print('hi')" in result.content


def test_read_file_truncates(workspace):
    big = "x" * 500
    (workspace.host_root / "big.txt").write_text(big, encoding="utf-8")
    result = workspace.read_file("big.txt", max_bytes=100)
    assert result.ok
    assert "truncated" in result.content
    assert len(result.content) < len(big)


def test_write_file_creates_parents(workspace):
    result = workspace.write_file("new/dir/file.txt", "hello")
    assert result.ok
    assert (workspace.host_root / "new" / "dir" / "file.txt").read_text() == "hello"


def test_write_file_blocks_escape(workspace, tmp_path):
    result = workspace.write_file("../evil.txt", "nope")
    assert not result.ok
    assert not (tmp_path / "evil.txt").exists()


def test_list_dir(workspace):
    result = workspace.list_dir("src")
    assert result.ok
    assert "app.py" in result.content


def test_list_dir_blocks_escape(workspace):
    result = workspace.list_dir("../../")
    assert not result.ok


def test_run_command_without_sandbox_fails_cleanly(workspace):
    result = workspace.run_command("echo hi")
    assert not result.ok
    assert "no sandbox" in result.content.lower()
