"""Reviewer agent tests with a scripted fake model."""

from __future__ import annotations

from langchain_core.messages import AIMessage

from factory.agents.reviewer import ReviewResult, format_review_comment, review_change


class FakeModel:
    def __init__(self, contents):
        self.contents = list(contents)
        self.calls = 0

    def invoke(self, messages):
        self.calls += 1
        return AIMessage(content=self.contents.pop(0))


GOOD = '{"verdict": "approve", "comments": ["looks right"], "risks": []}'
BAD = "I think this is fine, ship it!"
GOOD_FENCED = '```json\n{"verdict": "request_changes", "comments": ["weak test"], "risks": ["no edge case"]}\n```'


def run(model):
    return review_change(model, "title", "body", "diff", "tests passed")


def test_valid_json_approve():
    result = run(FakeModel([GOOD]))
    assert result.ok and result.attempts == 1
    assert result.verdict.verdict == "approve"


def test_invalid_then_valid_retries_once():
    model = FakeModel([BAD, GOOD])
    result = run(model)
    assert result.ok and result.attempts == 2 and model.calls == 2


def test_invalid_twice_fails():
    model = FakeModel([BAD, BAD])
    result = run(model)
    assert not result.ok and result.attempts == 2


def test_unknown_verdict_is_invalid():
    model = FakeModel(['{"verdict": "maybe", "comments": [], "risks": []}', GOOD])
    result = run(model)
    assert result.ok and result.attempts == 2


def test_markdown_fenced_json_accepted():
    result = run(FakeModel([GOOD_FENCED]))
    assert result.ok
    assert result.verdict.verdict == "request_changes"
    assert result.verdict.risks == ["no edge case"]


def test_format_comment_renders_verdict():
    result = run(FakeModel([GOOD]))
    body = format_review_comment(result)
    assert "approve" in body and "looks right" in body


def test_format_comment_handles_failure():
    body = format_review_comment(ReviewResult(ok=False, error="bad json"))
    assert "could not produce a valid review" in body
