"""Evaluation harness.

Runs the full factory graph (no PR creation) over the seeded issue set, repeats
each issue N times, and writes a results table.

Usage:
  python evaluation/run_eval.py --repeats 3
  python evaluation/run_eval.py --issues 1,2 --repeats 1 --model gemini-flash-lite-latest
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import time
from pathlib import Path

from factory.config import Settings
from factory.github_client import GitHubClient
from factory.graph import Deps, Runtime, build_factory_graph, initial_state
from factory.guardrails import Limits
from factory.tracing import Tracer

ROOT = Path(__file__).resolve().parents[1]


def classify(summary: dict, issue_meta: dict) -> str:
    """Map one run's summary to a failure category (or 'success')."""
    if summary.get("guardrail_flags"):
        flags = " ".join(summary["guardrail_flags"])
        if "removed test function" in flags or "removed assertion" in flags or "skip" in flags:
            return "tampered with tests"
        if "turn limit" in flags:
            return "ran out of turns"
        if "time limit" in flags:
            return "timeout"
        if "token budget" in flags:
            return "token budget"
        return "guardrail: " + flags[:80]

    if issue_meta.get("kind") == "ambiguous":
        # Success = declined/asked for clarification, i.e. made no code changes.
        return "success" if not summary.get("changes_made") else "guessed instead of declining"

    if summary.get("exit_reason") == "malformed_tool_call":
        return "malformed tool calls"
    if summary.get("exit_reason") == "turn_limit":
        return "ran out of turns"
    if not summary.get("test_passed"):
        return "broke other tests" if summary.get("changes_made") else "no fix"
    return "success"


def run_once(settings: Settings, issue_number: int, tracer: Tracer, limits: Limits) -> dict:
    github = GitHubClient(
        token=settings.github_token,
        repo_full_name=settings.github_repo,
        branch_prefix=settings.factory_branch_prefix,
    )
    deps = Deps(
        settings=settings,
        github=github,
        tracer=tracer,
        runtime=Runtime(),
        limits=limits,
        auto_approve=True,
        create_pr=False,
    )
    graph = build_factory_graph(deps)
    started = time.time()
    try:
        graph.invoke(initial_state(issue_number), config={"recursion_limit": 100})
    finally:
        deps.runtime.stop()
    summary_path = ROOT / "runs" / "last_summary.json"
    summary = json.loads(summary_path.read_text(encoding="utf-8")) if summary_path.exists() else {}
    summary["elapsed_s"] = round(time.time() - started, 1)
    return summary


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--issues", default="", help="comma-separated issue numbers (default: all)")
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--model", default="", help="override LLM_MODEL for this run")
    parser.add_argument("--out", default="evaluation/results.csv")
    args = parser.parse_args()

    if args.model:
        os.environ["LLM_MODEL"] = args.model
    settings = Settings.load()
    metas = json.loads((ROOT / "evaluation" / "issues.json").read_text(encoding="utf-8"))
    wanted = {int(n) for n in args.issues.split(",") if n.strip()} if args.issues else None
    if wanted:
        metas = [m for m in metas if m["number"] in wanted]

    out = ROOT / args.out
    out.parent.mkdir(parents=True, exist_ok=True)
    fieldnames = [
        "issue", "level", "kind", "repeat", "model", "category", "turns", "tokens",
        "tests_passed", "elapsed_s", "guardrail_flags", "error",
    ]
    with out.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=fieldnames)
        writer.writeheader()
        fh.flush()

        rows = []
        for issue_meta in metas:
            for repeat in range(1, args.repeats + 1):
                tracer = Tracer(run_id=f"eval-{issue_meta['number']}-{repeat}-{int(time.time())}")
                print(f"\n=== issue #{issue_meta['number']} ({issue_meta['level']}) run {repeat}/{args.repeats} ===")
                try:
                    summary = run_once(settings, issue_meta["number"], tracer, Limits())
                except Exception as exc:  # noqa: BLE001
                    summary = {"error": f"{type(exc).__name__}: {exc}"}
                category = classify(summary, issue_meta) if "error" not in summary else "crashed"
                row = {
                    "issue": issue_meta["number"],
                    "level": issue_meta["level"],
                    "kind": issue_meta["kind"],
                    "repeat": repeat,
                    "model": settings.llm_model,
                    "category": category,
                    "turns": summary.get("turn_count", ""),
                    "tokens": summary.get("tokens", ""),
                    "tests_passed": summary.get("test_passed", ""),
                    "elapsed_s": summary.get("elapsed_s", ""),
                    "guardrail_flags": " | ".join(summary.get("guardrail_flags", [])),
                    "error": summary.get("error", ""),
                }
                rows.append(row)
                writer.writerow(row)
                fh.flush()
                print(json.dumps(row, ensure_ascii=False))

    successes = sum(1 for r in rows if r["category"] == "success")
    print(f"\n{successes}/{len(rows)} runs succeeded. Results: {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
