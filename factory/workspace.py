"""Host-side git operations: clone, branch, diff, commit, push.

The sandbox never sees the token: pushes happen on the host with a one-off
credentialed URL that is never written to the repository config.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

AUTHOR_NAME = "Small Software Factory"
AUTHOR_EMAIL = "factory@users.noreply.github.com"


class GitError(RuntimeError):
    pass


def _git(repo: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()[:500]}")
    return proc


def clone_repo(repo_full_name: str, token: str, dest: str | Path, depth: int | None = 1) -> Path:
    dest = Path(dest)
    if dest.exists():
        raise GitError(f"Destination already exists: {dest}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://x-access-token:{token}@github.com/{repo_full_name}.git"
    cmd = ["git", "clone"]
    if depth:
        cmd += ["--depth", str(depth)]
    cmd += [url, str(dest)]
    proc = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        # Never echo the URL (it contains the token).
        raise GitError(f"git clone failed: {proc.stderr.strip()[:500]}")
    # Scrub the token from the remote URL: the sandbox can read .git/config.
    clean_url = f"https://github.com/{repo_full_name}.git"
    subprocess.run(
        ["git", "-C", str(dest), "remote", "set-url", "origin", clean_url],
        capture_output=True,
    )
    return dest


def create_branch(repo: Path, branch: str) -> None:
    _git(repo, "checkout", "-B", branch)


def default_branch(repo: Path) -> str:
    proc = _git(repo, "rev-parse", "--abbrev-ref", "HEAD")
    return proc.stdout.strip()


def current_diff(repo: Path) -> str:
    """Unified diff of the working tree vs HEAD, including new files."""
    _git(repo, "add", "-A", "-N")
    return _git(repo, "diff", check=False).stdout


def has_changes(repo: Path) -> bool:
    return bool(_git(repo, "status", "--porcelain").stdout.strip())


def commit_all(repo: Path, message: str) -> str:
    _git(repo, "add", "-A")
    _git(
        repo, "-c", f"user.name={AUTHOR_NAME}", "-c", f"user.email={AUTHOR_EMAIL}",
        "commit", "-m", message,
    )
    return _git(repo, "rev-parse", "HEAD").stdout.strip()


def push_branch(repo: Path, branch: str, repo_full_name: str, token: str) -> None:
    if not branch.startswith("factory/"):
        # Extra belt-and-braces; the client enforces this too.
        raise GitError(f"Refusing to push branch {branch!r} (must start with 'factory/').")
    url = f"https://x-access-token:{token}@github.com/{repo_full_name}.git"
    proc = subprocess.run(
        ["git", "-C", str(repo), "push", url, f"{branch}:{branch}"],
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    if proc.returncode != 0:
        raise GitError(f"git push failed: {proc.stderr.strip()[:500]}")
