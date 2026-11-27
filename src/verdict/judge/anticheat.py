"""Rejects generated patches/tests that 'fix' things by weakening tests or CI."""
from __future__ import annotations

import re

SKIP_PATTERNS = [
    r"pytest\.mark\.skip", r"pytest\.mark\.xfail", r"@unittest\.skip", r"pytest\.skip\(",
    r"\.skip\(", r"\.only\(", r"\bxit\(", r"\bxdescribe\(", r"it\.todo", r"test\.todo",
]
ASSERT_PATTERNS = [r"\bassert\b", r"\bexpect\(", r"assertEqual", r"assert[A-Z]\w*\(", r"\.should\b"]
PROTECTED_PATHS = (".github/", ".gitlab-ci", ".circleci/", "Jenkinsfile", ".verdict.yml", "azure-pipelines")


def _is_test_path(path: str) -> bool:
    p = path.lower()
    base = p.rsplit("/", 1)[-1]
    return ("/tests/" in f"/{p}" or "/test/" in f"/{p}" or "__tests__" in p or base.startswith("test_")
            or base.endswith("_test.py") or ".test." in base or ".spec." in base)


def check_patch(diff: str) -> list[str]:
    violations: list[str] = []
    current = ""
    deleted_file = False
    for line in diff.splitlines():
        if line.startswith("diff --git"):
            parts = line.split(" b/", 1)
            current = parts[1] if len(parts) == 2 else ""
            deleted_file = False
            if any(current.startswith(p) or p in current for p in PROTECTED_PATHS):
                violations.append(f"edits protected CI/config file {current}")
        elif line.startswith("deleted file mode") and _is_test_path(current):
            deleted_file = True
            violations.append(f"deletes test file {current}")
        elif line.startswith("-") and not line.startswith("---") and _is_test_path(current) and not deleted_file:
            if any(re.search(p, line) for p in ASSERT_PATTERNS):
                violations.append(f"removes an assertion in {current}: {line[1:].strip()[:80]}")
        elif line.startswith("+") and not line.startswith("+++"):
            if any(re.search(p, line) for p in SKIP_PATTERNS):
                violations.append(f"adds a skip/only marker in {current}: {line[1:].strip()[:80]}")
    return violations
