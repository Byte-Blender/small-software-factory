"""Routing tests for the full factory graph (pure functions)."""

from __future__ import annotations

from factory.graph import (
    route_after_approval,
    route_after_guardrail,
    route_after_pr,
    route_after_reviewer,
)


def test_guardrail_clean_goes_to_approval():
    assert route_after_guardrail({"guardrail_flags": []}) == "approval"


def test_guardrail_flagged_goes_to_cleanup():
    assert route_after_guardrail({"guardrail_flags": ["tamper"]}) == "cleanup"


def test_approval_approved_goes_to_pr():
    assert route_after_approval({"guardrail_flags": []}) == "pr"


def test_approval_rejected_goes_to_cleanup():
    assert route_after_approval({"guardrail_flags": ["rejected by human"]}) == "cleanup"


def test_pr_no_changes_skips_review():
    assert route_after_pr({"exit_reason": "no_changes"}) == "cleanup"
    assert route_after_pr({}) == "reviewer"


def test_reviewer_approve_cleans_up():
    state = {"reviewer_verdict": {"verdict": "approve"}, "retry_count": 0}
    assert route_after_reviewer(state) == "cleanup"


def test_reviewer_first_rejection_retries_once():
    state = {"reviewer_verdict": {"verdict": "request_changes"}, "retry_count": 1}
    assert route_after_reviewer(state) == "retry"


def test_reviewer_second_rejection_stops():
    state = {"reviewer_verdict": {"verdict": "request_changes"}, "retry_count": 2}
    assert route_after_reviewer(state) == "cleanup"
