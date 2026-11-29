"""Code-only claim checks: a 'fix' whose reproduction still fails, and a false 'no breaking changes'."""
from types import SimpleNamespace

from verdict.agents.runner import CaseRunner as Runner
from verdict.models import Case


def _runner(case):
    r = Runner.__new__(Runner)
    r.case = case
    r.raw_findings = []
    return r


def test_probe_taken_from_linked_issue():
    case = Case(case_id="c", type="pr", repo=".", title="Fix empty-cart crash", body="Fixes #1. No breaking changes.",
                meta={"linked_issue": {"title": "average() crashes", "body": "average([]) raises ZeroDivisionError"}})
    assert _runner(case)._claim_probes() == [{"call": "average([])", "expect": "no_error"}]


def test_no_probe_without_fix_claim_or_error():
    case = Case(case_id="c", type="pr", repo=".", title="Refactor", body="average([]) is slow")
    assert _runner(case)._claim_probes() == []


def test_no_breaking_claim_disproved_by_api_change():
    case = Case(case_id="c", type="pr", repo=".", title="t", body="No breaking changes.")
    base = [{"evidence_id": "E2", "kind": "api_diff", "valid": True, "result": {"breaking": ["calc.total"]}}]
    raws = _runner(case)._baseline_findings(base)
    assert any(x["category"] == "claim_false" and x["evidence_ids"] == ["E2"] for x in raws)


def test_question_calls_need_literal_args():
    case = Case(case_id="c", type="pr", repo=".", title="t", body="")
    r = _runner(case)
    r.judge = None
    assert r._question_calls("does total([0.005]) change?") is None     # no judge: nothing run
    assert r._CALL.findall("total() vs total([0.005])")[1] == ("total", "[0.005]")


def test_same_proof_is_one_finding_and_the_fuller_one_is_kept():
    from verdict.agents.facts import dedupe
    from verdict.models import Finding, FindingCategory as C, FindingVerdict as V
    rename = Finding(finding_id="F5", category=C.UNDECLARED_BEHAVIOUR_CHANGE, verdict=V.PROVEN,
                     title="API breaking change: parameter renamed",
                     fact="Contracts run by code on base and head (written by an agent): `total([60], coupon_code=\"TEN\")` "
                          "(same as before): base returned 54.0, head raised TypeError -> CHANGED; `total([5])` (same as "
                          "before): base returned 5, head returned 5 -> same. Public API signature changed: calc.total.",
                     evidence_ids=["E2", "E8"])
    wrong_title = Finding(finding_id="F7", category=C.UNDECLARED_BEHAVIOUR_CHANGE, verdict=V.PROVEN,
                          title="Coupon code validation is case-sensitive",
                          fact="Contracts run by code on base and head (written by an agent): `total([60], coupon_code='TEN')` "
                               "(same as before): base returned 54.0, head raised TypeError -> CHANGED.",
                          evidence_ids=["E12"])
    rounding = Finding(finding_id="F2", category=C.UNDECLARED_BEHAVIOUR_CHANGE, verdict=V.PROVEN,
                       title="rounding changed",
                       fact="Contracts run by code on base and head (written by an agent): `total([1.006])` (same as "
                            "before): base returned 1.01, head returned 1.0 -> CHANGED.", evidence_ids=["E7"])
    out = dedupe([rounding, wrong_title, rename])
    assert [f.title for f in out] == ["rounding changed", "API breaking change: parameter renamed"]
    assert "E12" in out[1].evidence_ids


def test_ci_log_line_gives_the_test_id_not_the_last_word():
    """'FAILED tests/x.py::test_y - assert 50 == 54.0' must bisect with tests/x.py::test_y (not '54.0')."""
    from verdict.models import CaseType, Evidence, EvidenceKind
    case = Case(case_id="b", type=CaseType.BUILD_FAILURE, repo=".", head_ref="h", meta={"last_green": "g"})
    r = _runner(case)
    ev = Evidence(evidence_id="E1", kind=EvidenceKind.PARSE_CI_LOG, valid=True, inputs={}, result={
        "failing": ["FAILED tests/test_calc.py::test_total_coupon - assert 50 == 54.0"]})
    calls = []

    class Box:
        def all_evidence(self):
            return [ev]

        def call(self, tool, args):
            calls.append((tool, args))
            return {"valid": False, "result": {}}
    r.toolbox, r.judge = Box(), object()
    r.policy = SimpleNamespace(kill_switch_active=lambda cid: False)
    r._fallback_note = lambda *a, **k: None
    r.trace = SimpleNamespace(emit=lambda e: None)
    assert r._failure_fallback() == []
    assert calls and calls[0] == ("bisect", {"test": "tests/test_calc.py::test_total_coupon"})


def test_one_broken_result_is_one_bug():
    """calc.total(x) and total(x) proving the same 54.0 -> 50: one 'real bug' row, not three."""
    from verdict.agents.facts import dedupe
    from verdict.models import Finding, FindingCategory as C, FindingVerdict as V
    row = lambda call, verb: (f"Contracts run by code on base and head (written by an agent): `{call}` ({verb}): "
                              f"base returned 54.0, head returned 50 -> {'CHANGED' if verb.startswith('same') else 'BROKEN on head'}.")
    change = Finding(finding_id="F1", category=C.UNDECLARED_BEHAVIOUR_CHANGE, verdict=V.PROVEN, title="discount changed",
                     fact=row("total([60], coupon_code='TEN')", "same as before"), evidence_ids=["E3"])
    bug_a = Finding(finding_id="F2", category=C.REAL_BUG, verdict=V.PROVEN, title="TEN applies $10 not 10%",
                    fact=row("total([60], coupon_code='TEN')", "must equal 54.0"), evidence_ids=["E3", "E4", "E8"])
    bug_b = Finding(finding_id="F3", category=C.REAL_BUG, verdict=V.PROVEN, title="regression",
                    fact=row("calc.total([60], coupon_code='TEN')", "must equal 54.0"), evidence_ids=["E2"])
    out = dedupe([change, bug_b, bug_a])
    assert len(out) == 1 and out[0].category == C.REAL_BUG and out[0].title == "TEN applies $10 not 10%"
    assert {"E2", "E3", "E4", "E8"} <= set(out[0].evidence_ids)


def test_each_claim_row_shows_its_own_proof():
    """'no breaking changes' is proven by the API break (not by an unrelated crash row); the crash claim keeps
    its own row; the proof column says STILL RAISES."""
    from verdict.agents.facts import _about, _rows_fact
    from verdict.report.render import short_proof
    rows = [{"call": "total([1.006])", "expect": "same_as_base", "ran": True, "changed": True,
             "base": "returned 1.01", "head": "returned 1.0"},
            {"call": "average([])", "expect": "raises:ZeroDivisionError", "ran": True, "holds_head": True,
             "base": "raised ZeroDivisionError", "head": "raised ZeroDivisionError"}]
    picked = _about(rows, {"title": "PR claim 'fixes empty-cart crash (average() on empty cart)'"})
    assert [x["call"] for x in picked] == ["average([])"]
    proof = short_proof(_rows_fact(picked))
    assert "average([])" in proof and "STILL RAISES" in proof
