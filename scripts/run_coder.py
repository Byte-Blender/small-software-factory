"""Phase 2 pass-check: let the coder fix one trivial bug while you watch.

Copies the demo repository to a scratch run directory, starts the sandbox,
runs the coder graph on a GitHub issue, then runs the test suite and prints the
diff. Nothing is pushed.

Usage: python scripts/run_coder.py [issue_number] [--repo path/to/demo/repo]
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
import time
from pathlib import Path

from factory.agents.coder import build_coder_graph, initial_coder_state
from factory.config import Settings
from factory.github_client import GitHubClient
from factory.guardrails import Limits
from factory.llm import make_chat_model
from factory.sandbox import Sandbox
from factory.tools import Workspace
from factory.tracing import Tracer

IGNORE = shutil.ignore_patterns(".git", "__pycache__", ".pytest_cache", ".venv", "*.pyc")


def fresh_copy(source: Path, dest: Path) -> Path:
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(source, dest, ignore=IGNORE)
    return dest


def print_diff(original: Path, modified: Path) -> None:
    import difflib

    skip = {".git", "__pycache__", ".pytest_cache", ".venv"}

    def collect(root: Path) -> dict[str, Path]:
        files: dict[str, Path] = {}
        for path in root.rglob("*"):
            if not path.is_file():
                continue
            rel = path.relative_to(root)
            if set(rel.parts) & skip or path.suffix == ".pyc":
                continue
            files[rel.as_posix()] = path
        return files

    old_tree, new_tree = collect(original), collect(modified)
    changed = 0
    for rel in sorted(set(old_tree) | set(new_tree)):
        old = old_tree[rel].read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if rel in old_tree else []
        new = new_tree[rel].read_text(encoding="utf-8", errors="replace").splitlines(keepends=True) if rel in new_tree else []
        if old == new:
            continue
        changed += 1
        print("".join(difflib.unified_diff(old, new, fromfile=f"a/{rel}", tofile=f"b/{rel}")))
    if not changed:
        print("(no changes)")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("issue", nargs="?", type=int, default=2)
    parser.add_argument("--repo", default=str(Path(__file__).resolve().parents[2] / "ssf-demo-inventory"))
    parser.add_argument("--max-turns", type=int, default=25)
    parser.add_argument("--max-seconds", type=int, default=600)
    args = parser.parse_args()

    settings = Settings.load()
    source = Path(args.repo).resolve()
    if not (source / "inventory").is_dir():
        print(f"Demo repo not found at {source}")
        return 2

    run_dir = fresh_copy(source, Path("runs") / f"issue-{args.issue}")
    print(f"scratch workspace: {run_dir}")

    gh = GitHubClient(
        token=settings.github_token,
        repo_full_name=settings.github_repo,
        branch_prefix=settings.factory_branch_prefix,
    )
    issue = gh.get_issue(args.issue)
    print(f"issue #{issue.number}: {issue.title}\n")

    model = make_chat_model(settings)
    limits = Limits(max_turns=args.max_turns, max_seconds=args.max_seconds, max_tokens=120_000)
    tracer = Tracer(run_id=f"issue-{args.issue}-{time.strftime('%Y%m%d-%H%M%S')}")

    sandbox = Sandbox(run_dir).start()
    try:
        workspace = Workspace(run_dir, sandbox=sandbox)
        graph = build_coder_graph(model, workspace, tracer, limits)
        state = initial_coder_state(issue.title, issue.body)

        start = time.time()
        final: dict = {}
        for update in graph.stream(
            state,
            config={"recursion_limit": limits.max_turns * 2 + 5},
            stream_mode="updates",
        ):
            for node, delta in update.items():
                final.update(delta or {})
                if node == "model_call":
                    msg = delta["messages"][-1]
                    calls = getattr(msg, "tool_calls", None)
                    if calls:
                        for call in calls:
                            print(f"  [{delta.get('turn_count')}] -> {call['name']}({str(call.get('args'))[:120]})")
                    else:
                        print(f"  [{delta.get('turn_count')}] final: {(msg.content or '')[:400]}")
                elif node == "tool_exec":
                    for msg in delta["messages"]:
                        first = (msg.content or "").strip().splitlines()
                        head = first[0][:160] if first else ""
                        print(f"      result: {head}")

        elapsed = time.time() - start

        print("\n== pytest in sandbox ==")
        tests = sandbox.exec("pytest -q", timeout=120)
        print((tests.stdout or tests.stderr).strip()[-800:])

        print("\n== diff ==")
        print_diff(source, run_dir)

        print("== summary ==")
        print(f"turns         : {final.get('turn_count')}")
        print(f"tokens        : {final.get('prompt_tokens', 0)} prompt + {final.get('completion_tokens', 0)} completion")
        print(f"exit reason   : {final.get('exit_reason') or 'finished normally'}")
        print(f"tests         : {'PASS' if tests.exit_code == 0 else 'FAIL'}")
        print(f"elapsed       : {elapsed:.1f}s")
        print(f"trace         : {tracer.path}")
        return 0 if tests.exit_code == 0 else 1
    finally:
        sandbox.stop()


if __name__ == "__main__":
    sys.exit(main())
