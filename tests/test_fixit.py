"""Fix-it: the AI writes the fix, code proves it (contracts now hold, old expectations still hold, suite passes)."""
from types import SimpleNamespace

from verdict.agents import fixit
from verdict.agents.livecheck import ISSUE_12, PR_BODY, PR_TITLE, build_pr_repo
from verdict.agents.tools import Toolbox
from verdict.interfaces import ListTrace, ScriptedLLM
from verdict.judge import Judge
from verdict.models import Case, CaseType, Finding, FindingCategory as C, FindingVerdict as V
from verdict.policy import VerdictPolicy

GOOD = [{"path": "calc.py", "find": "def average(xs):\n    return sum(xs) / len(xs)",
         "replace": "def average(xs):\n    if not xs:\n        return 0.0\n    return sum(xs) / len(xs)"}]
BAD = [{"path": "calc.py", "find": "    return sum(xs) / len(xs)", "replace": "    return 0.0"}]


def _setup(replies):
    repo, base, head = build_pr_repo()
    case = Case(case_id="fx", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head, title=PR_TITLE,
                body=PR_BODY, meta={"linked_issue": ISSUE_12})
    trace = ListTrace()
    judge = Judge(repo, trace=trace, case_id="fx")
    tb = Toolbox(case, judge, trace)
    ev = judge.check_contracts(base, head, [{"call": "average([])", "expect": "no_error"},
                                            {"call": "average([2, 4])", "expect": "equals:3"}])
    finding = Finding(finding_id="F1", category=C.CLAIM_FALSE, verdict=V.PROVEN, evidence_ids=[ev.evidence_id],
                      title="average() no longer crashes")
    llm = ScriptedLLM(fn=lambda msgs, tier: {"edits": replies.pop(0) if replies else [], "why": "guard empty list"})
    runner = SimpleNamespace(case=case, judge=judge, toolbox=tb, trace=trace, policy=VerdictPolicy(case, sandbox_enabled=True), llm=llm,
                             deps=None)
    return runner, finding, llm


def test_fixit_targets_are_the_broken_expectations():
    runner, finding, _ = _setup([])
    must, keep, modules = fixit.targets([finding], runner.toolbox, runner.case)
    assert [m["call"] for m in must] == ["average([])"] and must[0]["expect"] == "no_error"
    assert {k["call"] for k in keep} == {"average([2, 4])"} and modules == ["calc"]


def test_fixit_proves_a_good_fix():
    runner, finding, llm = _setup([GOOD])
    fix = fixit.run(runner, [finding])
    assert fix and fix["kind"] == "verify_fix" and fix["attempts"] == 1
    assert "if not xs:" in fix["files"]["calc.py"] and fix["suite"] == "pass"
    assert fix["must"][0]["holds"] is True
    assert llm.calls and llm.calls[0][0]["content"].startswith("You fix a bug that Verdict has PROVED")


def test_fixit_rejects_a_fix_that_breaks_what_held_then_retries():
    runner, finding, llm = _setup([BAD, GOOD])
    fix = fixit.run(runner, [finding])
    assert fix and fix["attempts"] == 2            # first fix broke average([2, 4]) == 3 and a test: rejected
    feedback = llm.calls[1][-1]["content"]
    assert "Your fix broke" in feedback and "average([2, 4])" in feedback


def test_fixit_gives_up_after_two_bad_fixes():
    runner, finding, _ = _setup([BAD, BAD])
    assert fixit.run(runner, [finding]) is None


def test_gate_allows_source_files_only_for_a_verified_fix():
    from verdict.models import Case as Cs
    case = Cs(case_id="c", type=CaseType.PR, repo="r", title="t", body="b")
    pol = VerdictPolicy(case)
    base = {"branch": "agent/verdict-c", "draft": True, "title": "[verdict] x", "files": {"calc.py": "x\n"}}
    assert not pol.check_output("open_draft_pr", base).allowed
    fix = {"evidence_id": "E9", "kind": "verify_fix", "paths": ["calc.py"]}
    assert pol.check_output("open_draft_pr", {**base, "fix": fix}).allowed
    assert not pol.check_output("open_draft_pr", {**base, "fix": fix, "files": {"other.py": "x\n"}}).allowed
    assert not pol.check_output("open_draft_pr", {**base, "fix": {**fix, "paths": [".github/workflows/ci.yml"]},
                                                  "files": {".github/workflows/ci.yml": "x\n"}}).allowed


def test_comment_and_draft_pr_show_the_fix():
    from verdict.models import Case as Cs, Verdict, VerdictStatus
    from verdict.report.render import render_comment, render_draft_pr
    fix = {"evidence_id": "E7", "kind": "verify_fix", "paths": ["calc.py"], "suite": "pass", "keep": 2,
           "must": [{"call": "average([])", "expect": "no_error", "holds": True, "now": "returned 0.0"}]}
    v = Verdict(case_id="c", status=VerdictStatus.COMPLETE, fix=fix)
    case = Cs(case_id="c", type=CaseType.PR, repo="r", title="t", body="b")
    body = render_comment(v, case)
    assert "Verified fix" in body and "`average([])` now returned 0.0" in body
    title, text = render_draft_pr(v, {"calc.py": "x", "tests/test_verdict_c.py": "y"})
    assert title.startswith("[verdict] verified fix + 1 test(s)") and "proved by code" in text
