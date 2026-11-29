"""@verdict questions in PR comments: maintainers only; answered with experiments; reply-only."""
from types import SimpleNamespace

import pytest

from verdict.agents.livecheck import PR_BODY, PR_TITLE, build_pr_repo
from verdict.agents.runner import run_case
from verdict.interfaces import ListTrace, ScriptedLLM
from verdict.judge import Judge
from verdict.models import Case, CaseType
from verdict.policy import VerdictPolicy
from verdict.report import FileOutbox, apply_actions
from verdict.triggers import IgnoredEvent, case_from_event


def _payload(body="@verdict does total() still round half up?", assoc="OWNER", login="ali", pr=True):
    return {"action": "created", "repository": {"full_name": "o/r"},
            "issue": {"number": 2, **({"pull_request": {"url": "x"}} if pr else {})},
            "comment": {"id": 99, "body": body, "author_association": assoc, "user": {"login": login, "type": "User"}}}


class _Client:
    repo = SimpleNamespace(get_pull=lambda n: SimpleNamespace(
        user=SimpleNamespace(login="bot-author"), body="Fixes #12", title="Fix", base=SimpleNamespace(sha="b" * 40),
        head=SimpleNamespace(sha="h" * 40)))


def test_question_case_from_comment():
    case = case_from_event("issue_comment", _payload(), client=_Client())
    assert case.type == CaseType.PR and case.meta["question"] == "does total() still round half up?"
    assert case.case_id == "ask-2-99" and case.head_ref == "h" * 40 and case.meta["question_by"] == "ali"


@pytest.mark.parametrize("kw", [dict(assoc="NONE"), dict(assoc="CONTRIBUTOR"), dict(body="nice work"),
                                dict(login="github-actions[bot]"), dict(pr=False), dict(body="@verdict   ")])
def test_question_refused(kw):
    with pytest.raises(IgnoredEvent):
        case_from_event("issue_comment", _payload(**kw), client=_Client())


def test_ask_mode_answers_with_experiments_and_only_replies(tmp_path):
    repo, base, head = build_pr_repo()
    case = Case(case_id="ask-1", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head, title=PR_TITLE,
                body=PR_BODY, meta={"question": "Does total() still round 0.005 up to 0.01?", "question_by": "ali",
                                    "mode": "ask"})
    replies = [
        {"reasoning": "hypothesis", "update_hypotheses": {"add": [{"text": "rounding changed", "confidence": 0.5}]}},
        {"reasoning": "test it", "hypothesis_id": "H1", "tool": "check_contracts",
         "args": {"contracts": [{"call": "total([0.005])", "expect": "same_as_base"}]}},
        {"reasoning": "done", "finish": {"summary": "No: total([0.005]) returned 0.0 on the PR (0.01 before).",
                                        "findings": [{"category": "undeclared_behaviour_change",
                                                      "title": "rounding changed", "evidence_ids": ["E1"],
                                                      "assessment": "floor instead of round"}]}},
    ]
    llm = ScriptedLLM(replies)
    trace = ListTrace()
    judge = Judge(repo, trace=trace, case_id="ask-1")
    policy = VerdictPolicy(case, sandbox_enabled=True)
    v = run_case(case, llm, judge=judge, policy=policy, trace=trace, traces_dir=str(tmp_path))
    assert [a.kind for a in v.actions] == ["post_comment"] and not v.labels
    assert v.summary.startswith("No: total([0.005]) returned 0.0") and len(llm.calls) == 3
    out = apply_actions(v, case, policy, FileOutbox(str(tmp_path)), trace)
    body = open(out[0]["ref"], encoding="utf-8").read()
    assert "Verdict's answer to @ali" in body and "Proven by running code" in body and "E1" in body


def test_answer_falls_back_to_the_proven_result_when_the_ai_did_not_answer():
    from verdict.models import Case, Finding, FindingCategory as C, FindingVerdict as V, Verdict
    from verdict.report.render import render_answer
    case = Case(case_id="a", type="pr", repo=".", meta={"question": "does total() round 0.005 up?", "question_by": "m"})
    f = Finding(finding_id="F1", category=C.UNDECLARED_BEHAVIOUR_CHANGE, verdict=V.PROVEN,
                title="total() no longer rounds 0.005 up to 0.01", fact="`total([0.005])` ... -> CHANGED.")
    from verdict.models import VerdictStatus
    v = Verdict(case_id="a", status=VerdictStatus.COMPLETE, findings=[f],
                summary="[code] total() no longer rounds 0.005 up to 0.01")
    text = render_answer(v, case)
    assert "written by code from the proven result below" in text and "[code]" not in text
    assert "No answer could be proven" not in text
