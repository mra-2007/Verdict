"""Hand-labelled training examples. Small on purpose: the models are hints for the agents, not judges.

CI_LOGS: short, typical CI failure excerpts written by the team (none copied from the Trap Pack), labelled with the
cause a human would assign. PR_EXAMPLES: diff metrics of typical pull requests, labelled 1 = needs a deep review.
"""
from __future__ import annotations

from typing import Any

CI_LOGS: list[tuple[str, str]] = [
    # --- real bugs: deterministic assertion / exception in project code
    ("FAIL tests/test_cart.py::test_total\nAssertionError: assert 41.0 == 40.5\nexit code 1", "real_bug"),
    ("Traceback (most recent call last):\n  File \"shop/calc.py\", line 4\nZeroDivisionError: division by zero", "real_bug"),
    ("FAIL src/price.test.ts > applies coupon\nExpected: 90\nReceived: 100", "real_bug"),
    ("E   KeyError: 'qty'\nshop/cart.py:22: KeyError\n1 failed, 40 passed", "real_bug"),
    ("TypeError: total() got an unexpected keyword argument 'coupon_code'\n1 failed", "real_bug"),
    ("FAILED tests/test_api.py::test_login - AttributeError: 'NoneType' object has no attribute 'id'", "real_bug"),
    ("java.lang.NullPointerException at com.shop.Cart.total(Cart.java:42)\nTests run: 12, Failures: 1", "real_bug"),
    ("FAIL tests/test_parse.py::test_dates\nassert parse('2026-01-05') == (2026, 1, 5)\nIndexError: list index out of range", "real_bug"),
    ("expect(received).toEqual(expected)\nExpected: [1, 2]\nReceived: [2, 1]\n1 failed", "real_bug"),
    # --- flaky tests: timing, ordering, randomness, passes on retry
    ("FAIL tests/test_queue.py::test_worker\nTimeout: test took longer than 5.0s\npassed on retry 2/3", "flaky_test"),
    ("flaky test detected: test_cache_expiry failed 1 of 3 runs\nAssertionError: assert 2 == 3", "flaky_test"),
    ("Retrying test_upload (attempt 2)... succeeded after 2 tries", "flaky_test"),
    ("test_sort_users intermittent failure: order-dependent result\nExpected: ['a', 'b']\nReceived: ['b', 'a']", "flaky_test"),
    ("AssertionError: race condition in test_counter: assert 99 == 100\nrerun passed", "flaky_test"),
    ("random seed 1734 -> test_shuffle failed; rerun with seed 42 passed", "flaky_test"),
    ("TimeoutError: timed out waiting for element #submit after 10s\nretrying", "flaky_test"),
    # --- dependency breaks
    ("ModuleNotFoundError: No module named 'requests'\nERROR collecting tests", "dependency_break"),
    ("ERROR: No matching distribution found for numpy==3.0.0", "dependency_break"),
    ("npm ERR! code ERESOLVE\nnpm ERR! could not resolve dependency: peer react@19", "dependency_break"),
    ("ImportError: cannot import name 'soft_unicode' from 'markupsafe'", "dependency_break"),
    ("Error: Cannot find module 'left-pad'\nRequire stack: src/index.js", "dependency_break"),
    ("ResolutionImpossible: version conflict between urllib3>=2 and botocore<1.30", "dependency_break"),
    ("ModuleNotFoundError: No module named 'pydantic.v1'\nImportError while loading conftest", "dependency_break"),
    # --- infrastructure
    ("No space left on device\nError: write /tmp/cache: disk full", "infra_failure"),
    ("The runner has received a shutdown signal. The operation was canceled.", "infra_failure"),
    ("Killed\nProcess completed with exit code 137 (out of memory)", "infra_failure"),
    ("curl: (6) Could not resolve host: registry.npmjs.org\ntemporary failure in name resolution", "infra_failure"),
    ("Error: connection refused 127.0.0.1:5432 (postgres service not ready)\nexit code 1", "infra_failure"),
    ("fatal: unable to access 'https://github.com/x/y': Failed to connect, ECONNRESET", "infra_failure"),
    ("503 Service Unavailable while downloading artifact\nnetwork is unreachable", "infra_failure"),
    ("Job was cancelled by a newer run\nThe operation was canceled.", "infra_failure"),
    # --- environment-dependent (time zone, locale, OS, date)
    ("[ci] env: TZ=Asia/Tokyo\nFAIL test_due_date\nExpected: \"2026-03-01\"\nReceived: \"2026-03-02\"", "environment_dependent_failure"),
    ("env TZ=America/Los_Angeles\nexpected 2026-07-04 got 2026-07-03\nAssertionError", "environment_dependent_failure"),
    ("LANG=de_DE.UTF-8\nAssertionError: assert '1,5' == '1.5' (locale decimal separator)", "environment_dependent_failure"),
    ("TZ=Europe/Berlin\nassert format_day(ts) == '2026-10-25'\nactual '2026-10-26'", "environment_dependent_failure"),
    ("FAIL only on windows-latest: path 'a\\\\b' != 'a/b'\nExpected: \"a/b\"\nReceived: \"a\\\\b\"", "environment_dependent_failure"),
    ("TZ=Australia/Sydney expected: 2026-12-31 received: 2027-01-01", "environment_dependent_failure"),
]

PR_FEATURES = ["log_lines_changed", "code_files", "no_test_changes", "logic_without_tests", "dependency_change",
               "install_script_added", "sensitive_paths", "automated_author", "docs_only", "deletes_tests"]


def pr_vector(m: dict[str, Any]) -> list[float]:
    import math
    lines = int(m.get("lines_added", 0) or 0) + int(m.get("lines_removed", 0) or 0)
    return [
        math.log10(1 + lines) / 3.0,
        min(int(m.get("code_files", 0) or 0), 10) / 10.0,
        float(int(m.get("test_files_changed", 0) or 0) == 0 and int(m.get("code_files", 0) or 0) > 0),
        float(bool(m.get("logic_without_tests"))),
        float(bool(m.get("dependency_files_changed"))),
        float(bool(m.get("install_script_added"))),
        float(bool(m.get("sensitive_paths_touched"))),
        float(bool(m.get("author_looks_automated"))),
        float(bool(m.get("docs_only"))),
        float(bool(m.get("tests_deleted"))),
    ]


def _pr(lines, code, tests, logic=False, dep=False, install=False, sens=False, bot=False, docs=False, deleted=False):
    return {"lines_added": lines, "lines_removed": 0, "code_files": code, "test_files_changed": tests,
            "logic_without_tests": logic, "dependency_files_changed": ["package.json"] if dep else [],
            "install_script_added": install, "sensitive_paths_touched": [".github/"] if sens else [],
            "author_looks_automated": bot, "docs_only": docs, "tests_deleted": deleted}


PR_EXAMPLES: list[tuple[dict[str, Any], int]] = [
    # safe-ish: docs, small changes with tests, typo fixes
    (_pr(4, 0, 0, docs=True), 0), (_pr(12, 0, 0, docs=True), 0), (_pr(8, 1, 1), 0), (_pr(20, 1, 1), 0),
    (_pr(3, 1, 0), 0), (_pr(30, 2, 2), 0), (_pr(15, 1, 1, bot=True), 0), (_pr(40, 2, 1), 0),
    (_pr(6, 1, 1), 0), (_pr(2, 1, 0), 0), (_pr(60, 3, 2), 0), (_pr(25, 1, 2), 0), (_pr(9, 0, 1), 0),
    (_pr(18, 1, 1, dep=True), 0), (_pr(5, 0, 0, docs=True, bot=True), 0),
    # risky: logic without tests, install scripts, CI/secret paths, dependency + bot, deleted tests, big diffs
    (_pr(80, 3, 0, logic=True), 1), (_pr(150, 5, 0, logic=True), 1), (_pr(10, 1, 0, install=True, dep=True), 1),
    (_pr(6, 0, 0, sens=True), 1), (_pr(40, 2, 0, logic=True, bot=True), 1), (_pr(30, 2, 1, deleted=True), 1),
    (_pr(400, 9, 1), 1), (_pr(12, 1, 0, dep=True, bot=True, install=True), 1), (_pr(90, 4, 0, bot=True), 1),
    (_pr(25, 1, 0, logic=True, sens=True), 1), (_pr(700, 12, 2), 1), (_pr(15, 1, 1, bot=True, logic=True), 1),
    (_pr(50, 2, 0, dep=True, logic=True), 1), (_pr(5, 1, 1, install=True), 1), (_pr(35, 2, 1, sens=True), 1),
    (_pr(11, 1, 1, bot=True, logic=True), 1),
]
