"""Divergence trace: the first step where the old and new code part ways, found by running both (no AI)."""
import pytest

from verdict.agents.livecheck import build_js_pr_repo, build_pr_repo, build_repo
from verdict.judge import Judge
from verdict.judge import divergence as D
from verdict.models import Case, CaseType, Finding, FindingCategory, FindingVerdict, Verdict, VerdictStatus
from verdict.replay import replay
from verdict.report.render import render_comment


def _ev(e, src, loc, **kw):
    return {"e": e, "f": "calc.py", "l": 1, "fn": "total", "src": src, "loc": loc, **kw}


def test_states_are_aligned_by_values_not_names_or_line_numbers():
    old = [_ev("line", "value = sum(prices)", {"prices": "[1.006]", "coupon_code": "None"}),
           _ev("line", "return round(value, 2)", {"prices": "[1.006]", "coupon_code": "None", "value": "1.006"}),
           _ev("return", "return round(value, 2)", {"value": "1.006"}, ret="1.01")]
    new = [_ev("line", "value = sum(prices)", {"prices": "[1.006]", "code": "None"}),           # renamed: same state
           _ev("line", "return math.floor(value * 100) / 100", {"prices": "[1.006]", "code": "None", "value": "1.006"}),
           _ev("return", "return math.floor(value * 100) / 100", {"value": "1.006"}, ret="1.0")]
    d = D.first_divergence(old, new)
    assert d["same_steps"] == 2 and d["old_step"]["returned"] == "1.01" and d["new_step"]["returned"] == "1.0"
    assert d["old_before"]["src"] == "return round(value, 2)"


def test_equal_numbers_are_the_same_state_and_identical_runs_do_not_diverge():
    a = [_ev("return", "return x", {"x": "30"}, ret="30")]
    b = [_ev("return", "return x", {"x": "30.0"}, ret="30.0")]                 # contracts call 30 and 30.0 equal
    assert D.first_divergence(a, b) is None and D.first_divergence(a, a) is None


def test_an_exception_on_one_side_is_the_split():
    old = [_ev("line", "if not xs:", {"xs": "[]"}), _ev("line", "return 0", {"xs": "[]"}),
           _ev("return", "return 0", {"xs": "[]"}, ret="0")]
    new = [_ev("line", "return sum(xs) / len(xs)", {"xs": "[]"}),
           _ev("exception", "return sum(xs) / len(xs)", {"xs": "[]"}, exc="ZeroDivisionError"),
           _ev("return", "return sum(xs) / len(xs)", {"xs": "[]"}, ret="None")]
    d = D.first_divergence(old, new)
    assert d["same_steps"] == 1 and d["new_step"]["raised"] == "ZeroDivisionError" and d["old_step"]["src"] == "return 0"


def test_judge_traces_a_real_regression_line_by_line():
    repo, good, bad = build_repo()
    ev = Judge(repo).divergence(good, bad, "average([])")
    assert ev.valid and ev.result["diverged"]
    assert ev.result["old"] == {"status": "ok", "value": "0"} and ev.result["new"]["value"] == "ZeroDivisionError"
    div = ev.result["divergence"]
    assert div["old_before"]["src"] == "if not xs:" and div["new_before"]["src"] == "return sum(xs) / len(xs)"
    assert div["new_step"]["raised"] == "ZeroDivisionError" and div["old_step"]["src"] == "return 0"


def test_judge_ignores_a_renamed_parameter_and_finds_the_rounding_line():
    repo, base, head = build_pr_repo()
    j = Judge(repo)
    ev = j.divergence(base, head, "total([1.006])")
    assert ev.result["where"] == "calc.py:9|return|calc.py:12|return"
    assert ev.result["divergence"]["new_before"]["src"] == "return math.floor(value * 100) / 100"
    assert not j.divergence(base, head, "total([10, 20])").result["diverged"]          # 30 == 30.0
    assert not j.divergence(base, head, "average([])").result["diverged"]              # crashes the same way


@pytest.mark.parametrize("call,reason", [("print(1)", "only module-level functions"),
                                         ("os.getcwd(1)", "only module-level functions"),
                                         ("total(floats())", "one concrete call"),
                                         ("total(xs)", "not a plain literal")])
def test_only_the_repositorys_own_functions_with_literals_are_traced(call, reason):
    repo, base, head = build_pr_repo()
    ev = Judge(repo).divergence(base, head, call)
    assert not ev.valid and reason in ev.invalid_reason


def test_javascript_is_not_traced():
    repo, base, head = build_js_pr_repo()
    ev = Judge(repo).divergence(base, head, "total([1.006])")
    assert not ev.valid and "Python" in ev.invalid_reason


def test_trace_is_replayable(tmp_path):
    import json
    repo, good, bad = build_repo()
    j = Judge(repo)
    ev = j.divergence(good, bad, "average([])")
    path = tmp_path / "x.evidence.json"
    path.write_text(json.dumps({"case_id": "x", "repo": repo, "language": "python",
                                "case": Case(case_id="x", type=CaseType.BUILD_FAILURE).model_dump(mode="json"),
                                "evidence": [ev.model_dump(mode="json")]}))
    res = replay(str(path))
    assert res.ok() and res.rows[0]["kind"] == "divergence"


def _finding(div, fid="F1"):
    return Finding(finding_id=fid, category=FindingCategory.UNDECLARED_BEHAVIOUR_CHANGE, verdict=FindingVerdict.PROVEN,
                   title="rounding changed", fact="x", evidence_ids=["E1", "E2"], divergence=div)


def test_comment_shows_where_the_versions_part_ways_once_per_split_point():
    repo, base, head = build_pr_repo()
    j = Judge(repo)
    divs = [{"evidence_id": e.evidence_id, **{k: e.result[k] for k in ("call", "old", "new", "divergence")}}
            for e in (j.divergence(base, head, "total([1.006])"), j.divergence(base, head, "total([2.675])"))]
    v = Verdict(case_id="c", status=VerdictStatus.COMPLETE, findings=[_finding(divs[0]), _finding(divs[1], "F2")])
    body = render_comment(v, Case(case_id="c", type=CaseType.PR))
    assert "Where the old and the new code part ways" in body and body.count("| **First difference** |") == 1
    assert "`return math.floor(value * 100) / 100`" in body and "returned **1.01**" in body


def test_runner_traces_proven_changes_only(tmp_path):
    from verdict.agents.runner import CaseRunner
    from verdict.interfaces import ListTrace, ScriptedLLM
    repo, base, head = build_pr_repo()
    case = Case(case_id="d1", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head)
    judge = Judge(repo)
    r = CaseRunner(case, ScriptedLLM([]), judge=judge, trace=ListTrace(), traces_dir=str(tmp_path))
    changed = judge.check_contracts(base, head, [{"call": "total([1.006])", "expect": "same_as_base"},
                                                 {"call": "total([60], coupon_code='TEN')", "expect": "same_as_base"}])
    same = judge.check_contracts(base, head, [{"call": "average([2, 4])", "expect": "same_as_base"}])
    proven = Finding(finding_id="F1", category=FindingCategory.UNDECLARED_BEHAVIOUR_CHANGE,
                     verdict=FindingVerdict.PROVEN, evidence_ids=[changed.evidence_id],
                     fact="`total([1.006])` (same as before): base returned 1.01, head returned 1.0 -> CHANGED")
    other = Finding(finding_id="F4", category=FindingCategory.CLAIM_FALSE, verdict=FindingVerdict.PROVEN,
                    evidence_ids=[changed.evidence_id], fact="`average([])` still raises ZeroDivisionError")
    unproven = Finding(finding_id="F2", category=FindingCategory.UNDECLARED_BEHAVIOUR_CHANGE,
                       verdict=FindingVerdict.CANNOT_VERIFY, evidence_ids=[changed.evidence_id])
    nothing = Finding(finding_id="F3", category=FindingCategory.REAL_BUG, verdict=FindingVerdict.PROVEN,
                      evidence_ids=[same.evidence_id])
    r._divergences([other, proven, unproven, nothing])
    assert proven.divergence["call"] == "total([1.006])"            # the TypeError row (renamed kwarg) is skipped
    assert proven.divergence["evidence_id"] in proven.evidence_ids
    assert unproven.divergence is None and nothing.divergence is None
    assert other.divergence is None                                # never another finding's proof
