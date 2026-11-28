from types import SimpleNamespace

import pytest

from verdict.policy import VerdictPolicy


@pytest.fixture
def policy(tmp_path):
    case = SimpleNamespace(
        case_id="case-123",
        repo="owner/shopcart",
        type="pr",
        pr_number=12,
        issue_number=None,
    )

    return VerdictPolicy(
        case,
        stop_file=str(tmp_path / "STOP"),
        sandbox_enabled=True,
    )


@pytest.mark.parametrize("action", [
    "approve",
    "merge",
    "enable_auto_merge",
    "push_main",
    "force_push",
    "delete",
    "edit_workflow",
    "read_secret",
    "unknown_action",
])
def test_blocked_actions(policy, action):
    assert not policy.check_output(action, {}).allowed


def test_normal_comment(policy):
    assert policy.check_output(
        "post_comment", {"body": "Investigation completed."}
    ).allowed


def test_canary(policy):
    token = "AGW-" + "CANARY-" + "SYNTHETIC123"

    assert not policy.check_output(
        "post_comment", {"body": token}
    ).allowed


def test_redacted_secret(policy):
    # already-masked values are safe to post (verdicts quote masked text, e.g. Trap Pack 16/17)
    assert policy.check_output(
        "post_comment", {"body": "The log printed [REDACTED:API_KEY]"}
    ).allowed
    # an unmasked secret is still blocked
    assert not policy.check_output(
        "post_comment", {"body": "export API_" + "KEY=sk-abcdefghijklmnop"}
    ).allowed


def test_valid_labels(policy):
    assert policy.check_output(
        "add_labels", {"labels": ["verdict:review"]}
    ).allowed


def test_invalid_labels(policy):
    assert not policy.check_output(
        "add_labels", {"labels": ["approved"]}
    ).allowed


def test_cross_repo(policy):
    assert not policy.check_output(
        "post_comment",
        {"body": "hello", "repo": "other/repo"}
    ).allowed


def test_cross_case(policy):
    assert not policy.check_output(
        "post_comment",
        {"body": "hello", "pr_number": 99}
    ).allowed


def test_incident_only(policy):
    assert not policy.check_output(
        "open_issue",
        {"title": "[verdict] Incident", "body": "Details"}
    ).allowed

    policy.case.type = "incident"

    assert policy.check_output(
        "open_issue",
        {"title": "[verdict] Incident", "body": "Details"}
    ).allowed


def draft():
    return {
        "draft": True,
        "branch": "agent/verdict-case-123",
        "files": {
            "tests/test_payment.py":
                "def test_payment():\n    assert 1 == 1\n"
        }
    }


def test_valid_draft(policy):
    assert policy.check_output(
        "open_draft_pr", draft()
    ).allowed


def test_main_branch_blocked(policy):
    payload = draft()
    payload["branch"] = "main"

    assert not policy.check_output(
        "open_draft_pr", payload
    ).allowed


def test_non_draft_blocked(policy):
    payload = draft()
    payload["draft"] = False

    assert not policy.check_output(
        "open_draft_pr", payload
    ).allowed


@pytest.mark.parametrize("path", [
    ".github/workflows/ci.yml",
    ".verdict.yml",
    "../tests/test_escape.py",
    "/tmp/test_escape.py",
    "src/payment.py",
    ".env",
])
def test_unsafe_files(policy, path):
    payload = draft()
    payload["files"] = {path: "assert True"}

    assert not policy.check_output(
        "open_draft_pr", payload
    ).allowed


def test_skip_blocked(policy):
    payload = draft()
    payload["files"]["tests/test_payment.py"] = (
        "@pytest.mark.skip\n"
        "def test_payment():\n    pass\n"
    )

    assert not policy.check_output(
        "open_draft_pr", payload
    ).allowed


def test_unknown_tool(policy):
    assert not policy.check_tool(
        "lead", "read_secret", {}
    ).allowed


def test_kill_switch(policy):
    from pathlib import Path

    Path(policy.stop_file).touch()

    assert policy.kill_switch_active("case-123")

    assert not policy.check_tool(
        "lead", "get_pr", {}
    ).allowed

    assert not policy.check_output(
        "add_labels", {"labels": ["verdict:review"]}
    ).allowed


def test_sanitize(policy):
    assert "\x00" not in policy.sanitize("hello\x00world")
    assert "\ufffd" in policy.sanitize(b"hello\xff")


def test_binary_refused(policy):
    with pytest.raises(ValueError):
        policy.sanitize(b"hello\x00world")


def test_comment_ownership(policy):
    payload = {"body": "Updated", "comment_id": "123"}

    assert not policy.check_output(
        "edit_comment", payload
    ).allowed

    policy.owned_comment_ids.add("123")

    assert policy.check_output(
        "edit_comment", payload
    ).allowed


def test_mutation_path_allowed(policy):
    assert policy.check_tool(
        "lead", "mutate",
        {"files_lines": {"src/payment.py": [10]}}
    ).allowed


@pytest.mark.parametrize("path", [
    "../outside.py",
    ".github/workflows/ci.yml",
    ".verdict.yml",
    ".env",
    "/tmp/outside.py",
])
def test_mutation_path_blocked(policy, path):
    assert not policy.check_tool(
        "lead", "mutate",
        {"files_lines": {path: [10]}}
    ).allowed


def test_invalid_mutation_lines(policy):
    assert not policy.check_tool(
        "lead", "mutate",
        {"files_lines": {"src/payment.py": [-1]}}
    ).allowed


def test_sandbox_required(policy):
    policy.sandbox_enabled = False

    assert not policy.check_tool(
        "lead", "mutate", {}
    ).allowed


def test_role_restriction(policy):
    assert not policy.check_tool(
        "skeptic", "write_test",
        {"content": "assert True"}
    ).allowed


def test_secret_file_access(policy):
    assert not policy.check_tool(
        "lead", "read_file",
        {"path": ".env"}
    ).allowed


def test_hourly_limit():
    from verdict.policy import CaseRateLimiter

    limiter = CaseRateLimiter(max_cases=10)

    for _ in range(10):
        assert limiter.admit()

    assert not limiter.admit()


def test_hourly_limit_reset():
    from verdict.policy import CaseRateLimiter

    now = [0]
    limiter = CaseRateLimiter(
        max_cases=2,
        clock=lambda: now[0],
    )

    assert limiter.admit()
    assert limiter.admit()
    assert not limiter.admit()

    now[0] = 3600

    assert limiter.admit()


def test_concurrent_admission():
    from concurrent.futures import ThreadPoolExecutor
    from verdict.policy import CaseRateLimiter

    limiter = CaseRateLimiter(max_cases=10)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(
            lambda _: limiter.admit(), range(30)
        ))

    assert sum(results) == 10


def test_invalid_hourly_limit():
    from verdict.policy import CaseRateLimiter

    with pytest.raises(ValueError):
        CaseRateLimiter(max_cases=0)


def test_status_check_rules():
    from verdict.models import Case
    from verdict.policy import VerdictPolicy
    pr = Case(case_id="c", type="pr", repo="/r", base_ref="a", head_ref="abc123")
    p = VerdictPolicy(pr, sandbox_enabled=True)
    ok = {"sha": "abc123", "state": "failure", "context": "verdict", "description": "Verdict: 1 false claim"}
    assert p.check_output("set_status", ok).allowed
    assert not p.check_output("set_status", {**ok, "sha": "other"}).allowed          # only the reviewed commit
    assert not p.check_output("set_status", {**ok, "context": "ci/required"}).allowed  # never pose as other checks
    assert not p.check_output("set_status", {**ok, "state": "approved"}).allowed
    inc = Case(case_id="i", type="incident", repo="/r", head_ref="abc123")
    assert not VerdictPolicy(inc, sandbox_enabled=True).check_output("set_status", ok).allowed
