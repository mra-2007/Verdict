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
