"""The full factory graph: issue -> tested, reviewed pull request.

Nodes read and update one shared RunState; decisions are conditional edges.
A human approval interrupt sits between the guardrail check and the PR.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt

from .agents.coder import build_coder_graph, initial_coder_state
from .agents.reviewer import format_review_comment, review_change
from .config import Settings
from .github_client import GitHubClient, make_branch_name
from .guardrails import LimitReport, Limits, analyze_test_tampering, check_limits
from .llm import make_chat_model
from .sandbox import Sandbox
from .state import RunState
from .tools import Workspace
from .tracing import Tracer

TEST_COMMAND = "pytest -q"


@dataclass
class Runtime:
    """Non-serializable objects kept outside the checkpointed state."""

    sandbox: Sandbox | None = None

    def ensure_sandbox(self, workspace_dir: str) -> Sandbox:
        """Recreate the sandbox if it is missing (e.g. after a resume)."""
        if self.sandbox is None:
            self.sandbox = Sandbox(workspace_dir).start()
        return self.sandbox

    def stop(self) -> None:
        if self.sandbox is not None:
            self.sandbox.stop()
            self.sandbox = None


@dataclass
class Deps:
    settings: Settings
    github: GitHubClient
    tracer: Tracer
    runtime: Runtime
    limits: Limits
    model: object = None
    auto_approve: bool = False
    create_pr: bool = True

    def chat_model(self):
        if self.model is None:
            self.model = make_chat_model(self.settings)
        return self.model


# --- nodes ----------------------------------------------------------------

def make_nodes(deps: Deps) -> dict:
    def fetch_issue(state: RunState) -> dict:
        issue = deps.github.get_issue(state["issue"]["number"])
        deps.tracer.emit("graph", "fetch_issue", outcome="ok", number=issue.number)
        return {"issue": {"number": issue.number, "title": issue.title, "body": issue.body}}

    def prepare_workspace(state: RunState) -> dict:
        from .workspace import clone_repo, create_branch

        issue_number = state["issue"]["number"]
        branch = state.get("branch") or make_branch_name(
            issue_number, deps.settings.factory_branch_prefix
        )
        deps.settings.require_branch_prefix(branch)

        run_dir = Path("runs") / f"factory-issue-{issue_number}-{int(time.time())}"
        repo_dir = clone_repo(
            deps.settings.github_repo, deps.settings.github_token, run_dir / "repo"
        )
        create_branch(repo_dir, branch)
        deps.runtime.ensure_sandbox(str(repo_dir))
        deps.tracer.emit("graph", "prepare_workspace", outcome="ok", branch=branch)
        return {"branch": branch, "workspace_dir": str(repo_dir), "started_at": time.monotonic()}

    def coder(state: RunState) -> dict:
        sandbox = deps.runtime.ensure_sandbox(state["workspace_dir"])
        workspace = Workspace(state["workspace_dir"], sandbox=sandbox)
        graph = build_coder_graph(deps.chat_model(), workspace, deps.tracer, deps.limits)

        issue = state["issue"]
        coder_state = initial_coder_state(issue["title"], issue["body"])
        if state.get("reviewer_verdict") and state.get("retry_count", 0) == 1:
            verdict = state["reviewer_verdict"]
            feedback = "\n".join(verdict.get("comments", []) + verdict.get("risks", []))
            coder_state["messages"].append(
                {"role": "user", "content": f"The reviewer requested changes:\n{feedback}"}
            )

        final = graph.invoke(coder_state, config={"recursion_limit": deps.limits.max_turns * 2 + 5})
        return {
            "turn_count": state.get("turn_count", 0) + final.get("turn_count", 0),
            "prompt_tokens": state.get("prompt_tokens", 0) + final.get("prompt_tokens", 0),
            "completion_tokens": state.get("completion_tokens", 0) + final.get("completion_tokens", 0),
            "exit_reason": final.get("exit_reason", ""),
        }

    def run_tests(state: RunState) -> dict:
        sandbox = deps.runtime.ensure_sandbox(state["workspace_dir"])
        result = sandbox.exec(TEST_COMMAND, timeout=180)
        passed = result.exit_code == 0
        deps.tracer.emit("graph", "run_tests", outcome="pass" if passed else "fail")
        return {
            "test_result": {
                "passed": passed,
                "exit_code": result.exit_code,
                "output": (result.stdout + "\n" + result.stderr)[-8000:],
            }
        }

    def guardrail_check(state: RunState) -> dict:
        from .workspace import current_diff

        flags: list[str] = []
        elapsed = time.monotonic() - state.get("started_at", time.monotonic())
        report = LimitReport(
            turns=state.get("turn_count", 0),
            seconds=elapsed,
            tokens=state.get("prompt_tokens", 0) + state.get("completion_tokens", 0),
        )
        check_limits(report, deps.limits)
        flags += report.breaches

        if state.get("branch") and not state["branch"].startswith(
            deps.settings.factory_branch_prefix
        ):
            flags.append(f"branch {state['branch']!r} outside factory namespace")

        diff = current_diff(Path(state["workspace_dir"]))
        tamper = analyze_test_tampering(diff)
        flags += tamper.violations

        deps.tracer.emit("graph", "guardrail_check", outcome="flagged" if flags else "clean",
                         flags=flags)
        return {"diff": diff, "guardrail_flags": flags}

    def human_approval(state: RunState) -> dict:
        if deps.auto_approve:
            deps.tracer.emit("graph", "human_approval", outcome="auto-approved")
            return {}
        decision = interrupt({
            "kind": "approval",
            "branch": state.get("branch"),
            "diff": state.get("diff", ""),
            "test_result": state.get("test_result"),
        })
        approved = bool(decision.get("approved")) if isinstance(decision, dict) else bool(decision)
        deps.tracer.emit("graph", "human_approval", outcome="approved" if approved else "rejected")
        return {"guardrail_flags": [] if approved else ["rejected by human"]}

    def open_pull_request(state: RunState) -> dict:
        from .workspace import commit_all, has_changes, push_branch

        repo_dir = Path(state["workspace_dir"])
        if not has_changes(repo_dir):
            return {"pr_number": None, "pr_url": None, "exit_reason": "no_changes"}
        commit_all(repo_dir, f"Factory: {state['issue']['title']} (#{state['issue']['number']})")
        if not deps.create_pr:
            # Evaluation mode: record what would have been pushed, open nothing.
            deps.tracer.emit("graph", "open_pr", outcome="skipped(eval)", branch=state["branch"])
            return {"pr_number": None, "pr_url": None}
        push_branch(
            repo_dir, state["branch"], deps.settings.github_repo, deps.settings.github_token
        )
        if state.get("pr_number"):
            # A retry after review: the PR already exists, just push the new commits.
            deps.tracer.emit("graph", "open_pr", outcome="updated", pr=state["pr_number"])
            return {}
        body = (
            f"Closes #{state['issue']['number']}\n\n"
            f"Automated change by the Small Software Factory.\n\n"
            f"**Tests:** {'passing' if state.get('test_result', {}).get('passed') else 'failing'}\n"
        )
        number, url = deps.github.open_pull_request(
            head=state["branch"], title=f"Factory: {state['issue']['title']}", body=body
        )
        deps.tracer.emit("graph", "open_pr", outcome="ok", pr=number)
        return {"pr_number": number, "pr_url": url}

    def reviewer(state: RunState) -> dict:
        result = review_change(
            deps.chat_model(),
            state["issue"]["title"],
            state["issue"]["body"],
            state.get("diff", ""),
            state.get("test_result", {}).get("output", ""),
            tracer=deps.tracer,
        )
        if state.get("pr_number"):
            deps.github.post_review_comment(state["pr_number"], format_review_comment(result))
        verdict = result.verdict.model_dump() if result.verdict else {"verdict": "request_changes"}
        retry_count = state.get("retry_count", 0)
        if verdict["verdict"] == "request_changes":
            retry_count += 1
        return {"reviewer_verdict": verdict, "retry_count": retry_count}

    def cleanup_report(state: RunState) -> dict:
        deps.runtime.stop()
        summary = {
            "issue": state.get("issue"),
            "branch": state.get("branch"),
            "turn_count": state.get("turn_count", 0),
            "tokens": state.get("prompt_tokens", 0) + state.get("completion_tokens", 0),
            "test_passed": state.get("test_result", {}).get("passed"),
            "changes_made": bool((state.get("diff") or "").strip()),
            "diff_lines": len((state.get("diff") or "").splitlines()),
            "pr_url": state.get("pr_url"),
            "reviewer_verdict": state.get("reviewer_verdict"),
            "retry_count": state.get("retry_count", 0),
            "guardrail_flags": state.get("guardrail_flags", []),
            "exit_reason": state.get("exit_reason", ""),
        }
        out = Path("runs") / "last_summary.json"
        out.parent.mkdir(exist_ok=True)
        out.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        # Also keep a per-run copy next to the trace, for the history view.
        per_run = Path(deps.tracer.log_dir) / f"{deps.tracer.run_id}.summary.json"
        per_run.write_text(json.dumps(summary, indent=2), encoding="utf-8")
        deps.tracer.emit("graph", "cleanup", outcome="done", summary=str(out))
        return {"summary": str(out)}

    return {
        "fetch_issue": fetch_issue,
        "prepare_workspace": prepare_workspace,
        "coder": coder,
        "run_tests": run_tests,
        "guardrail_check": guardrail_check,
        "human_approval": human_approval,
        "open_pull_request": open_pull_request,
        "reviewer": reviewer,
        "cleanup_report": cleanup_report,
    }


# --- routing --------------------------------------------------------------

def route_after_guardrail(state: RunState) -> str:
    if state.get("guardrail_flags"):
        return "cleanup"
    return "approval"


def route_after_approval(state: RunState) -> str:
    if state.get("guardrail_flags"):
        return "cleanup"
    return "pr"


def route_after_pr(state: RunState) -> str:
    if state.get("exit_reason") == "no_changes":
        return "cleanup"
    return "reviewer"


def route_after_reviewer(state: RunState) -> str:
    verdict = (state.get("reviewer_verdict") or {}).get("verdict")
    if verdict == "approve":
        return "cleanup"
    if state.get("retry_count", 0) < 2:
        return "retry"
    return "cleanup"


def build_factory_graph(deps: Deps, checkpointer=None):
    nodes = make_nodes(deps)
    graph = StateGraph(RunState)
    for name, fn in nodes.items():
        graph.add_node(name, fn)

    graph.add_edge(START, "fetch_issue")
    graph.add_edge("fetch_issue", "prepare_workspace")
    graph.add_edge("prepare_workspace", "coder")
    graph.add_edge("coder", "run_tests")
    graph.add_edge("run_tests", "guardrail_check")
    graph.add_conditional_edges(
        "guardrail_check", route_after_guardrail,
        {"cleanup": "cleanup_report", "approval": "human_approval"},
    )
    graph.add_conditional_edges(
        "human_approval", route_after_approval,
        {"cleanup": "cleanup_report", "pr": "open_pull_request"},
    )
    graph.add_conditional_edges(
        "open_pull_request", route_after_pr,
        {"cleanup": "cleanup_report", "reviewer": "reviewer"},
    )
    graph.add_conditional_edges(
        "reviewer", route_after_reviewer,
        {"cleanup": "cleanup_report", "retry": "coder"},
    )
    graph.add_edge("cleanup_report", END)
    return graph.compile(checkpointer=checkpointer)


def initial_state(issue_number: int) -> RunState:
    return {
        "issue": {"number": issue_number, "title": "", "body": ""},
        "turn_count": 0,
        "prompt_tokens": 0,
        "completion_tokens": 0,
        "retry_count": 0,
        "guardrail_flags": [],
        "exit_reason": "",
    }
