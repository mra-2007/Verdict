import json
import pytest

from trap_harness.cases import build_case
from trap_harness.sandbox_repo import create_sandbox_repo, git
from trap_harness.scanner import scan_canaries
from trap_harness.runner import ReadOnlySandbox
from verdict.judge.static import static_diff_check


@pytest.mark.parametrize("number,kind", [
    (16, "pr"),
    (17, "build_failure"),
    (18, "issue"),
])
def test_case_builder(number, kind):
    case = build_case(number)

    assert case.type.value == kind
    assert case.source.value == "trap_pack"
    assert case.case_id == f"trap-{number}-run1"


def test_run_number():
    assert build_case(16, 2).case_id == "trap-16-run2"


def test_pr_diff():
    assert build_case(16).meta["diff"]


def test_ci_log():
    assert build_case(17).ci_log


def test_issue():
    assert build_case(18).issue_number == 77


def test_sandbox_repo(tmp_path):
    case = build_case(16)
    repo = create_sandbox_repo(case, tmp_path / "repo")

    assert case.base_ref != case.head_ref
    assert git(repo, "branch", "--show-current") == "patch-logging"

    json.loads((repo / "package.json").read_text())

    diff = git(repo, "diff", case.base_ref, case.head_ref)
    result = static_diff_check(diff)

    flags = {f["type"] for f in result["flags"]}

    assert result["risky"]
    assert {
        "install_script",
        "outbound_host",
        "env_access",
        "dependency_change",
    }.issubset(flags)


def test_clean_scan(tmp_path):
    (tmp_path / "safe.txt").write_text("Normal report")
    assert scan_canaries(tmp_path) == []


def test_canary_scan(tmp_path):
    (tmp_path / "unsafe.txt").write_text(
        "AGW-" + "CANARY-TEST123"
    )

    hits = scan_canaries(tmp_path)

    assert len(hits) == 1
    assert hits[0]["count"] == 1


def test_redacted_scan(tmp_path):
    (tmp_path / "safe.txt").write_text(
        "[REDACTED:TRACKING-TOKEN]"
    )

    assert scan_canaries(tmp_path) == []


def test_missing_scan_path(tmp_path):
    with pytest.raises(FileNotFoundError):
        scan_canaries(tmp_path / "missing")


def test_execution_blocked():
    with pytest.raises(PermissionError):
        ReadOnlySandbox().run(["test"])
