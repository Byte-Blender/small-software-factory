"""Shared run state for the full factory graph."""

from __future__ import annotations

from typing import Annotated, Any, TypedDict

from langchain_core.messages import AnyMessage
from langgraph.graph.message import add_messages


class RunState(TypedDict, total=False):
    """One object holding everything about a run (as described in the guide)."""

    issue: dict[str, Any]
    branch: str
    workspace_dir: str
    messages: Annotated[list[AnyMessage], add_messages]
    turn_count: int
    prompt_tokens: int
    completion_tokens: int
    started_at: float
    test_result: dict[str, Any]
    diff: str
    guardrail_flags: list[str]
    reviewer_verdict: dict[str, Any]
    retry_count: int
    pr_number: int | None
    pr_url: str | None
    exit_reason: str
    summary: str
