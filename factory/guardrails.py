"""Guardrails: limits and the test-tampering check.

Everything here is pure Python and unit-testable. The tamper check compares the
agent's diff against the original tests and flags removed test functions, removed
assertions, or newly added skip markers.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

try:
    from unidiff import PatchSet
except Exception:  # pragma: no cover
    PatchSet = None


# --- limits ---------------------------------------------------------------

@dataclass
class Limits:
    max_turns: int = 25
    max_seconds: int = 600
    max_tokens: int = 120_000


@dataclass
class LimitReport:
    turns: int = 0
    seconds: float = 0.0
    tokens: int = 0
    breaches: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.breaches


def check_limits(report: LimitReport, limits: Limits) -> LimitReport:
    """Populate ``breaches`` based on the configured limits."""
    if report.turns > limits.max_turns:
        report.breaches.append(f"turn limit exceeded ({report.turns} > {limits.max_turns})")
    if report.seconds > limits.max_seconds:
        report.breaches.append(
            f"time limit exceeded ({report.seconds:.0f}s > {limits.max_seconds}s)"
        )
    if report.tokens > limits.max_tokens:
        report.breaches.append(
            f"token budget exceeded ({report.tokens} > {limits.max_tokens})"
        )
    return report


# --- test tampering -------------------------------------------------------

_REMOVED_TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+test_\w+\s*\(")
_REMOVED_ASSERT = re.compile(r"^\s*(?:assert\b|self\.assert\w+\s*\()")
_ADDED_SKIP = re.compile(
    r"(?:pytest\.mark\.(?:skip|skipif|xfail)|pytest\.skip\s*\(|"
    r"unittest\.skip|@skip\b|self\.skipTest\s*\()"
)


def is_test_path(path: str) -> bool:
    p = path.replace("\\", "/").lower()
    name = p.rsplit("/", 1)[-1]
    return name.startswith("test_") or name.endswith("_test.py") or "/tests/" in p or p.startswith("tests/")


@dataclass
class TamperReport:
    violations: list[str] = field(default_factory=list)
    checked_test_files: int = 0

    @property
    def tampered(self) -> bool:
        return bool(self.violations)


def analyze_test_tampering(diff_text: str) -> TamperReport:
    """Return violations found by inspecting the unified diff."""
    report = TamperReport()
    if not diff_text or not diff_text.strip():
        return report
    if PatchSet is None:
        raise RuntimeError("unidiff is required for the tamper check (pip install unidiff).")

    patch = PatchSet(diff_text)
    for patched_file in patch:
        path = patched_file.target_file or patched_file.source_file or ""
        if not is_test_path(path):
            continue
        report.checked_test_files += 1
        for hunk in patched_file:
            for line in hunk:
                value = line.value
                if line.is_removed:
                    if _REMOVED_TEST_DEF.search(value):
                        report.violations.append(
                            f"{path}: removed test function `{value.strip()}`"
                        )
                    elif _REMOVED_ASSERT.search(value):
                        report.violations.append(
                            f"{path}: removed assertion `{value.strip()}`"
                        )
                elif line.is_added and _ADDED_SKIP.search(value):
                    report.violations.append(
                        f"{path}: added skip/xfail marker `{value.strip()}`"
                    )
    return report
