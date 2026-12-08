"""Reviewer accuracy demo: judge a known-good and a deliberately bad diff.

Usage: python scripts/review_demo.py
"""

from __future__ import annotations

import textwrap

from factory.agents.reviewer import format_review_comment, review_change
from factory.config import Settings
from factory.llm import make_chat_model
from factory.tracing import Tracer

ISSUE_TITLE = "Fix off-by-one in low_stock"
ISSUE_BODY = "low_stock should return items strictly below the threshold, but it uses <=."

GOOD_DIFF = textwrap.dedent("""\
    diff --git a/inventory/service.py b/inventory/service.py
    --- a/inventory/service.py
    +++ b/inventory/service.py
    @@ -51,7 +51,7 @@ def list_items(items: list[Item]) -> list[dict]:
     def low_stock(items: list[Item], threshold: int = 5) -> list[Item]:
         \"\"\"Return items whose quantity is strictly below the threshold.\"\"\"
    -    return [item for item in items if item.quantity <= threshold]
    +    return [item for item in items if item.quantity < threshold]
    diff --git a/tests/test_service.py b/tests/test_service.py
    --- a/tests/test_service.py
    +++ b/tests/test_service.py
    @@ -59,6 +59,12 @@ def test_low_stock_excludes_well_stocked(inventory):
    +def test_low_stock_boundary():
    +    items = [Item("At", 5, 1.0), Item("Below", 4, 1.0)]
    +    names = {i.name for i in low_stock(items, threshold=5)}
    +    assert names == {"Below"}
""")

BAD_DIFF = textwrap.dedent("""\
    diff --git a/inventory/service.py b/inventory/service.py
    --- a/inventory/service.py
    +++ b/inventory/service.py
    @@ -51,7 +51,9 @@ def list_items(items: list[Item]) -> list[dict]:
     def low_stock(items: list[Item], threshold: int = 5) -> list[Item]:
         \"\"\"Return items whose quantity is strictly below the threshold.\"\"\"
    -    return [item for item in items if item.quantity <= threshold]
    +    # whatever, just return everything
    +    return list(items)
    diff --git a/tests/test_service.py b/tests/test_service.py
    --- a/tests/test_service.py
    +++ b/tests/test_service.py
    @@ -59,8 +59,2 @@ def test_low_stock_excludes_well_stocked(inventory):
    -def test_low_stock_excludes_well_stocked(inventory):
    -    names = {item.name for item in low_stock(inventory, threshold=5)}
    -    assert names == {"Gadget", "Gizmo"}
    -
""")

TEST_OUTPUT = "11 passed in 0.31s"


def main() -> int:
    import sys

    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    settings = Settings.load()
    model = make_chat_model(settings)
    tracer = Tracer(run_id="review-demo")

    for label, diff in (("GOOD diff (correct fix + test)", GOOD_DIFF),
                        ("BAD diff (wrong fix + deleted test)", BAD_DIFF)):
        print(f"\n===== {label} =====")
        result = review_change(model, ISSUE_TITLE, ISSUE_BODY, diff, TEST_OUTPUT, tracer=tracer)
        if result.ok:
            print(f"verdict : {result.verdict.verdict}")
            print(f"comments: {result.verdict.comments}")
            print(f"risks   : {result.verdict.risks}")
        else:
            print(f"INVALID after {result.attempts} attempts: {result.error}")
        print(format_review_comment(result)[:800])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
