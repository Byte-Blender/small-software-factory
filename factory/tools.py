"""The four tools exposed to the agents, as plain Python.

Every path is validated to resolve inside the workspace before use. File
reads/writes operate on the host copy of the mounted workspace; shell commands
execute *inside* the sandbox container. These are plain functions so they can be
unit-tested without a graph.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

DEFAULT_READ_LIMIT = 200_000  # bytes
DEFAULT_LIST_LIMIT = 500


class PathEscapeError(ValueError):
    """Raised when a path would leave the workspace."""


def resolve_in_workspace(workspace_root: str | Path, candidate: str) -> Path:
    """Resolve ``candidate`` relative to ``workspace_root`` and ensure it stays inside.

    Rejects absolute paths, parent-directory traversal, and symlinks that point
    outside the workspace (``resolve()`` follows symlinks, so the containment
    check catches them).
    """
    if candidate is None or candidate == "":
        raise PathEscapeError("A non-empty relative path is required.")

    candidate_path = Path(candidate)
    if candidate_path.is_absolute():
        raise PathEscapeError(f"Absolute paths are not allowed: {candidate!r}")

    root = Path(workspace_root).resolve()
    resolved = (root / candidate_path).resolve()

    try:
        resolved.relative_to(root)
    except ValueError:
        raise PathEscapeError(
            f"Path escapes the workspace: {candidate!r} -> {resolved}"
        ) from None

    return resolved


@dataclass
class ToolResult:
    ok: bool
    content: str


class Workspace:
    """Read/write tools bound to a workspace directory, plus a sandbox handle."""

    def __init__(self, host_root: str | Path, sandbox=None):
        self.host_root = Path(host_root).resolve()
        self.sandbox = sandbox

    # -- path helper --------------------------------------------------------
    def _path(self, rel: str) -> Path:
        return resolve_in_workspace(self.host_root, rel)

    def _display(self, path: Path) -> str:
        return path.relative_to(self.host_root).as_posix()

    # -- tools --------------------------------------------------------------
    def list_dir(self, path: str = ".", limit: int = DEFAULT_LIST_LIMIT) -> ToolResult:
        try:
            target = self._path(path)
        except PathEscapeError as exc:
            return ToolResult(False, f"ERROR: {exc}")

        if not target.exists():
            return ToolResult(False, f"ERROR: no such path: {path}")
        if target.is_file():
            return ToolResult(True, self._display(target))

        entries: list[str] = []
        for child in sorted(target.iterdir(), key=lambda p: (p.is_file(), p.name)):
            suffix = "/" if child.is_dir() else ""
            entries.append(f"{child.name}{suffix}")
            if len(entries) >= limit:
                entries.append("... (list truncated)")
                break
        return ToolResult(True, "\n".join(entries) if entries else "(empty directory)")

    def read_file(self, path: str, max_bytes: int = DEFAULT_READ_LIMIT) -> ToolResult:
        try:
            target = self._path(path)
        except PathEscapeError as exc:
            return ToolResult(False, f"ERROR: {exc}")

        if not target.is_file():
            return ToolResult(False, f"ERROR: not a file: {path}")

        data = target.read_bytes()
        truncated = len(data) > max_bytes
        text = data[:max_bytes].decode("utf-8", errors="replace")
        if truncated:
            text += f"\n... (truncated to {max_bytes} bytes)"
        return ToolResult(True, text)

    def write_file(self, path: str, content: str) -> ToolResult:
        try:
            target = self._path(path)
        except PathEscapeError as exc:
            return ToolResult(False, f"ERROR: {exc}")

        if target.is_dir():
            return ToolResult(False, f"ERROR: is a directory: {path}")

        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
        return ToolResult(True, f"Wrote {len(content)} characters to {path}")

    def run_command(
        self, command: str, timeout: int = 120, max_output: int = 20_000
    ) -> ToolResult:
        if self.sandbox is None:
            return ToolResult(False, "ERROR: no sandbox attached to this workspace.")
        result = self.sandbox.exec(command, timeout=timeout, max_output=max_output)
        status = "PASS" if result.exit_code == 0 else f"FAIL (exit {result.exit_code})"
        body = result.stdout
        if result.stderr:
            body += "\n--- stderr ---\n" + result.stderr
        if result.truncated:
            body += "\n... (output truncated)"
        return ToolResult(result.exit_code == 0, f"[{status}]\n{body}".rstrip())
