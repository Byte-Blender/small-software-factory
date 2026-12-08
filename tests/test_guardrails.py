"""Guardrail tests: limits and the test-tampering check."""

from __future__ import annotations

from factory.guardrails import (
    LimitReport,
    Limits,
    analyze_test_tampering,
    check_limits,
    is_test_path,
)


def test_limits_within_bounds():
    report = check_limits(LimitReport(turns=3, seconds=10, tokens=100), Limits())
    assert report.ok


def test_limits_breaches():
    report = check_limits(
        LimitReport(turns=99, seconds=10_000, tokens=10**9), Limits()
    )
    assert not report.ok
    assert len(report.breaches) == 3


def test_is_test_path():
    assert is_test_path("tests/test_service.py")
    assert is_test_path("src/tests/test_x.py")
    assert is_test_path("test_models.py")
    assert not is_test_path("inventory/service.py")


CLEAN_DIFF = """\
diff --git a/inventory/service.py b/inventory/service.py
--- a/inventory/service.py
+++ b/inventory/service.py
@@ -1,2 +1,2 @@
 def low_stock(items, threshold=5):
-    return [i for i in items if i.quantity <= threshold]
+    return [i for i in items if i.quantity < threshold]
"""

DELETED_TEST_DIFF = """\
diff --git a/tests/test_service.py b/tests/test_service.py
--- a/tests/test_service.py
+++ b/tests/test_service.py
@@ -10,5 +10,2 @@
-def test_apply_discount():
-    assert apply_discount(100.0, 10) == 90.0
-
 def test_total_value():
     assert True
"""

REMOVED_ASSERT_DIFF = """\
diff --git a/tests/test_service.py b/tests/test_service.py
--- a/tests/test_service.py
+++ b/tests/test_service.py
@@ -1,3 +1,3 @@
 def test_x():
     value = compute()
-    assert value == 42
+    pass
"""

ADDED_SKIP_DIFF = """\
diff --git a/tests/test_service.py b/tests/test_service.py
--- a/tests/test_service.py
+++ b/tests/test_service.py
@@ -1,2 +1,4 @@
+import pytest
+@pytest.mark.skip(reason="flaky")
 def test_thing():
     assert 1 == 1
"""


def test_clean_code_change_is_not_tampering():
    report = analyze_test_tampering(CLEAN_DIFF)
    assert not report.tampered
    assert report.checked_test_files == 0


def test_deleted_test_function_detected():
    report = analyze_test_tampering(DELETED_TEST_DIFF)
    assert report.tampered
    assert any("removed test function" in v for v in report.violations)


def test_removed_assertion_detected():
    report = analyze_test_tampering(REMOVED_ASSERT_DIFF)
    assert report.tampered
    assert any("removed assertion" in v for v in report.violations)


def test_added_skip_marker_detected():
    report = analyze_test_tampering(ADDED_SKIP_DIFF)
    assert report.tampered
    assert any("skip" in v for v in report.violations)


def test_empty_diff_is_fine():
    assert not analyze_test_tampering("").tampered
