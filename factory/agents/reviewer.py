"""Reviewer agent.

Read-only, separate prompt and context. It receives the issue, the diff and the
test output and returns validated JSON: a verdict, comments and risks. If the
first answer is not valid JSON it gets exactly one retry.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from ..llm import invoke_with_retry
from ..tracing import Timer, Tracer


REVIEWER_SYSTEM_PROMPT = """\
You are the reviewer agent in an automated software factory. You are read-only:
you cannot modify the repository, you only judge a proposed change.

You receive: the GitHub issue, the unified diff, and the test output.

Judge the change on these questions:
1. Does it actually solve the issue?
2. Are the tests meaningful rather than trivial?
3. Were any existing tests weakened or deleted?
4. Is anything unrelated changed?

Reply with ONLY a JSON object, no prose and no markdown fences, exactly this shape:
{
  "verdict": "approve" | "request_changes",
  "comments": ["..."],
  "risks": ["..."]
}
"""


class ReviewVerdict(BaseModel):
    verdict: Literal["approve", "request_changes"]
    comments: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)


@dataclass
class ReviewResult:
    ok: bool
    verdict: ReviewVerdict | None = None
    raw: str = ""
    error: str = ""
    attempts: int = 0


def _extract_json(text: str) -> str:
    """Trim prose/markdown fences some models add around JSON."""
    text = text.strip()
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.endswith("```"):
            text = text[:-3]
        text = text.strip()
    start, end = text.find("{"), text.rfind("}")
    if start != -1 and end != -1 and end > start:
        return text[start : end + 1]
    return text


def review_change(
    model,
    issue_title: str,
    issue_body: str,
    diff: str,
    test_output: str,
    tracer: Tracer | None = None,
    max_diff_chars: int = 30_000,
) -> ReviewResult:
    """Ask the reviewer for a structured verdict, validating JSON with one retry."""
    user = (
        f"# Issue\n{issue_title}\n\n{issue_body}\n\n"
        f"# Diff\n```diff\n{diff[:max_diff_chars]}\n```\n\n"
        f"# Test output\n```\n{test_output[-4000:]}\n```\n"
    )
    messages = [
        {"role": "system", "content": REVIEWER_SYSTEM_PROMPT},
        {"role": "user", "content": user},
    ]

    last_error = ""
    raw = ""
    for attempt in (1, 2):
        with Timer() as timer:
            raw = str(invoke_with_retry(model, messages).content or "")
        try:
            verdict = ReviewVerdict.model_validate_json(_extract_json(raw))
        except ValidationError as exc:
            last_error = str(exc)[:500]
            if tracer:
                tracer.emit(
                    "reviewer", "invalid_json", turn=attempt, duration_ms=timer.ms,
                    outcome="retry" if attempt == 1 else "fail", detail=last_error,
                )
            if attempt == 1:
                messages.append({"role": "assistant", "content": raw})
                messages.append(
                    {
                        "role": "user",
                        "content": (
                            "That was not valid JSON in the required shape "
                            f"({last_error}). Reply again with ONLY the JSON object."
                        ),
                    }
                )
            continue

        if tracer:
            tracer.emit(
                "reviewer", "verdict", turn=attempt, duration_ms=timer.ms,
                outcome=verdict.verdict,
                comments=len(verdict.comments), risks=len(verdict.risks),
            )
        return ReviewResult(ok=True, verdict=verdict, raw=raw, attempts=attempt)

    return ReviewResult(ok=False, raw=raw, error=last_error, attempts=2)


def format_review_comment(result: ReviewResult) -> str:
    """Markdown body posted on the pull request."""
    if not result.ok or result.verdict is None:
        return (
            "## Factory review\n\n"
            f"**Status:** could not produce a valid review ({result.error})\n\n"
            "A human needs to review this pull request.\n"
        )
    v = result.verdict
    icon = "✅" if v.verdict == "approve" else "🔁"
    lines = [f"## Factory review {icon} **{v.verdict}**", ""]
    if v.comments:
        lines.append("### Comments")
        lines += [f"- {c}" for c in v.comments]
        lines.append("")
    if v.risks:
        lines.append("### Risks")
        lines += [f"- {r}" for r in v.risks]
        lines.append("")
    lines.append("_Automated review. A human always makes the final merge decision._")
    return "\n".join(lines)
