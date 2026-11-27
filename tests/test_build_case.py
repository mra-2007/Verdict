

def test_proven_build_finding_is_remembered(tmp_path):
    """Clerk memory is written by code only from proven findings, and recall finds it."""
    from verdict.agents.runner import CaseRunner
    from verdict.clerk import recall_precedent
    from verdict.models import Case, Finding, FindingCategory, FindingVerdict
    case = Case(case_id="m1", type="build_failure", repo="/tmp/r", head_ref="HEAD")
    r = CaseRunner.__new__(CaseRunner)
    from verdict.interfaces import ListTrace
    r.trace = ListTrace()
    fs = [Finding(finding_id="F1", category=FindingCategory.FLAKY_TEST, verdict=FindingVerdict.PROVEN, title="test_retry_payment",
                  fact="`test_retry_payment` passed 6/10 runs", evidence_ids=["E1"]),
          Finding(finding_id="F2", category=FindingCategory.REAL_BUG, verdict=FindingVerdict.INCONCLUSIVE, title="guess")]
    r._remember(case, fs, "x")
    got = recall_precedent("/tmp/r", "test_retry_payment flaky")
    assert len(got) == 1 and got[0]["classification"] == "flaky_test"
