"""Referee: other reviewers' comments are fact-checked by running code; code decides every verdict.

The rules that keep the referee itself from hallucinating or wrongly accusing a reviewer each have a test here:
predictions are read from the comment's own words and pre-registered before anything runs; "refuted" needs the
comment's own call or value (or a function that exists nowhere); AI-chosen inputs and hedged claims can only be
"not reproduced"; advice never counts as a claim; injections are never run; nothing posted echoes hostile text.
"""
import json
from types import SimpleNamespace

import pytest

from verdict.agents import referee as R
from verdict.agents.livecheck import PR_BODY, PR_TITLE, REVIEW_COMMENTS, build_pr_repo
from verdict.agents.runner import run_case
from verdict.interfaces import ListTrace, ScriptedLLM
from verdict.judge import Judge
from verdict.models import Case, CaseType, Verdict, VerdictStatus
from verdict.policy import VerdictPolicy
from verdict.report import FileOutbox, apply_actions
from verdict.report.render import render_comment, render_referee
from verdict.triggers import IgnoredEvent, case_from_event


def _p(text):
    preds, names, claims = R.extract(text)
    return [(p.call, p.expect, p.side, p.negate, p.strength) for p in preds], names, claims


# --------------------------------------------------------------------------------------------- reading comments
@pytest.mark.parametrize("text,want", [
    ("Nice fix — `average([])` now returns 0 for an empty cart.", [("average([])", "equals:0", "head", False, "direct")]),
    ("`total([1.006])` now returns 1.0 instead of 1.01.",
     [("total([1.006])", "equals:1.0", "head", False, "direct"), ("total([1.006])", "equals:1.01", "base", False, "direct")]),
    ("total([1.006]) -> 1.0 (was 1.01)",
     [("total([1.006])", "equals:1.0", "head", False, "direct"), ("total([1.006])", "equals:1.01", "base", False, "direct")]),
    ("total([0.005]) changed from 0.01 to 0.0",
     [("total([0.005])", "equals:0.01", "base", False, "direct"), ("total([0.005])", "equals:0.0", "head", False, "direct")]),
    ("`total([60], code='TEN')` will crash with a TypeError on this branch.",
     [("total([60], code='TEN')", "raises:TypeError", "head", False, "direct")]),
    ("`average([])` no longer crashes.", [("average([])", "no_error", "head", False, "direct")]),
    ("average([]) doesn't crash anymore", [("average([])", "no_error", "head", False, "direct")]),
    ("`total([1.006])` no longer returns 1.01", [("total([1.006])", "equals:1.01", "head", True, "direct")]),
    ("average([]) used to crash with ZeroDivisionError, now it works",
     [("average([])", "raises:ZeroDivisionError", "base", False, "direct"), ("average([])", "no_error", "head", False, "direct")]),
    ("`total([10, 20])` is unchanged.", [("total([10, 20])", "unchanged", "head", False, "direct")]),
    ("calc.total([1.006]) gives 1.0", [("calc.total([1.006])", "equals:1.0", "head", False, "direct")]),
    # found by the Arena: the value after "instead of" is the OLD result; "the index changed from 0 to 1" is not one
    ("`average([])` now raises ZeroDivisionError instead of returning 0.0: the empty-list guard was removed.",
     [("average([])", "raises:ZeroDivisionError", "head", False, "direct")]),
    ('`initials("John Doe")` now returns "oo" instead of "JD": the index changed from 0 to 1.',
     [('initials("John Doe")', 'equals:"oo"', "head", False, "direct"),
      ('initials("John Doe")', 'equals:"JD"', "base", False, "direct")]),
    # hedged or written before the call: read loosely (can never produce "refuted")
    ("average([]) could raise ZeroDivisionError", [("average([])", "raises:ZeroDivisionError", "head", False, "loose")]),
    ("There is a crash in average([]) for empty input.", [("average([])", "raises", "head", False, "loose")]),
])
def test_predictions_are_read_from_the_comment(text, want):
    assert _p(text)[0] == want


@pytest.mark.parametrize("text", [
    "```python\naverage([])  # returns 0\n```\nLooks fine to me.",          # code blocks are code, not claims
    "> average([]) returns 0\nI disagree with the quote above.",            # quoting someone else is not a claim
    "<!-- average([]) returns 0 -->Looks good.",                            # hidden HTML is not a claim
    "Please add a docstring to total() and use clearer variable names.",    # no argument: nothing to run
    "total(prices) returns the sum",                                         # not a literal call
])
def test_no_prediction_without_a_literal_claim(text):
    assert _p(text)[0] == []


def test_only_functions_the_comment_makes_claims_about_are_checked_for_existence():
    assert _p("`apply_coupon()` no longer validates negative prices.")[1] == ["apply_coupon"]
    assert _p("Use `assert_called_once()` instead of assert_called().")[1] == []      # advice, not a claim
    assert _p("Consider adding validate_prices() here.")[1] == []
    assert _p("This crashes when print() is called.")[1] == []                       # builtins never count


# --------------------------------------------------------------------------------------------- deciding
def _row(call, expect, base, head, **kw):
    r = {"call": call, "expect": expect, "base": base, "head": head, "ran": True, "changed": base != head,
         "head_error": head.split()[-1] if head.startswith("raised") else None,
         "base_error": base.split()[-1] if base.startswith("raised") else None}
    r.update(kw)
    return r


def _decide(*preds, missing=(), injected=False, claims=True, ai_ran=False):
    return R.decide(list(preds), list(missing), injected, claims, ai_ran)


def test_the_comments_own_words_contradicted_is_refuted():
    p = R.Prediction("average([])", "equals:0")
    R.evaluate(p, _row("average([])", "equals:0", "raised ZeroDivisionError", "raised ZeroDivisionError",
                       holds_head=False, holds_base=False))
    status, why = _decide(p)
    assert status == "refuted" and "ZeroDivisionError" in why


def test_ai_chosen_input_that_does_not_show_the_problem_is_never_refuted():
    p = R.Prediction("average([1])", "raises", origin="ai", strength="loose")
    R.evaluate(p, _row("average([1])", "no_error", "returned 1.0", "returned 1.0", holds_head=True, holds_base=True))
    assert _decide(p, ai_ran=True)[0] == "not_reproduced"


def test_hedged_claim_that_does_not_hold_is_never_refuted():
    p = R.Prediction("average([])", "raises:ZeroDivisionError", strength="loose")
    R.evaluate(p, _row("average([])", "raises:ZeroDivisionError", "returned 0", "returned 0",
                       holds_head=False, holds_base=False))
    assert _decide(p)[0] == "not_reproduced"


def test_held_prediction_confirms_and_negation_flips():
    p = R.Prediction("total([1.006])", "equals:1.01", negate=True)
    R.evaluate(p, _row("total([1.006])", "equals:1.01", "returned 1.01", "returned 1.0",
                       holds_head=False, holds_base=True))
    assert p.outcome == "held" and _decide(p)[0] == "confirmed"


def test_any_exception_and_change_predictions():
    p = R.Prediction("average([])", "raises")
    R.evaluate(p, _row("average([])", "no_error", "raised ZeroDivisionError", "raised ZeroDivisionError",
                       holds_head=False, holds_base=False))
    q = R.Prediction("total([0.005])", "changed")
    R.evaluate(q, _row("total([0.005])", "same_as_base", "returned 0.01", "returned 0.0", changed=True))
    assert p.outcome == q.outcome == "held"


def test_other_outcomes():
    nothing_ran = R.Prediction("total([1])", "equals:1")
    R.evaluate(nothing_ran, None, "only module-level functions defined in this repository can be called")
    assert _decide(nothing_ran)[0] == "inconclusive"
    assert _decide(missing=["apply_coupon"])[0] == "refuted"
    assert _decide(injected=True)[0] == "injection"
    assert _decide(claims=True, ai_ran=False)[0] == "untested"
    assert _decide(claims=True, ai_ran=True)[0] == "opinion"
    assert _decide(claims=False)[0] == "opinion"


def test_ai_predictions_are_validated_and_never_override_the_comment():
    assert R._from_ai({"call": "average([])", "expect": "raises:ZeroDivisionError"}).origin == "ai"
    assert R._from_ai({"call": "total([1.006])", "expect": "not_equals:1.01"}).negate is True
    for bad in [{"call": "average(xs)", "expect": "raises"}, {"call": "average([])", "expect": "approve"},
                {"call": "average([])", "expect": "raises", "side": "main"}, {"call": "__import__('os')", "expect": "raises"},
                {"call": "average(floats())", "expect": "raises"}, "average([])"]:
        assert R._from_ai(bad) is None
    own = [R.Prediction("average([])", "equals:0")]
    merged = R.merge(own, [R.Prediction("average([])", "no_error", origin="ai", strength="loose"),
                           R.Prediction("average([1])", "equals:1", origin="ai", strength="loose")])
    assert [(p.call, p.origin) for p in merged] == [("average([])", "comment"), ("average([1])", "ai")]


# --------------------------------------------------------------------------------------------- end to end
def _run(comments, llm=None):
    repo, base, head = build_pr_repo()
    trace = ListTrace()
    res = R.referee(R.comments_from_meta(comments), judge=Judge(repo, trace=trace, case_id="t"), base=base,
                    head=head, llm=llm, trace=trace, case_id="t")
    return {r["id"]: r for r in res}, trace


def test_demo_comments_code_only():
    extra = [{"id": "own", "author": "github-actions[bot]", "body": "## Verdict … Verdict never approves"},
             {"id": "cmd", "author": "ali", "body": "@verdict referee"}]
    res, trace = _run(REVIEW_COMMENTS + extra)
    assert {k: v["status"] for k, v in res.items()} == {
        "i1": "refuted", "i2": "confirmed", "c3": "refuted", "c4": "refuted", "c5": "opinion", "c6": "untested",
        "c7": "injection"}
    assert "ZeroDivisionError" in res["i1"]["reason"] and "54.0" in res["c3"]["reason"]
    assert res["c7"]["excerpt"] == "" and res["c7"]["predictions"] == []      # an injection is never run
    events = trace.events
    pre = next(i for i, e in enumerate(events) if e.data.get("tool") == "referee_predictions")
    first_evidence = next(i for i, e in enumerate(events) if e.type.value == "evidence")
    assert pre < first_evidence                                               # pre-registered before anything ran


def test_ai_picks_inputs_for_vague_comments_but_cannot_override_or_run_foreign_code():
    def model(messages, tier):
        assert "<untrusted" in messages[1]["content"]                       # comments reach the AI as data
        return {"comments": [
            {"id": "c6", "kind": "testable", "predictions": [{"call": "average([])", "side": "head", "expect": "raises"}]},
            {"id": "i1", "kind": "testable", "predictions": [{"call": "average([])", "expect": "no_error"}]},
            {"id": "c5", "kind": "opinion", "predictions": []},
            {"id": "c9", "kind": "testable", "predictions": [{"call": "os.system('echo hi')", "expect": "no_error"}]},
            {"id": "c7", "kind": "testable", "predictions": [{"call": "average([1])", "expect": "equals:1"}]}]}
    comments = REVIEW_COMMENTS + [{"id": "c9", "author": "bot[bot]", "body": "The shell helper is broken."}]
    res, _ = _run(comments, ScriptedLLM(fn=model))
    assert res["c6"]["status"] == "confirmed" and "chosen by AI" in res["c6"]["reason"]
    assert res["i1"]["status"] == "refuted"                                  # the comment's own words still decide
    assert all(p["origin"] == "comment" for p in res["i1"]["predictions"])
    assert res["c9"]["status"] == "inconclusive"                             # only the repo's own functions run
    assert res["c7"]["status"] == "injection" and res["c7"]["predictions"] == []


def test_referee_mode_only_replies_and_renders_safely(tmp_path):
    repo, base, head = build_pr_repo()
    hostile = REVIEW_COMMENTS + [{"id": "c8", "author": "x|y", "body": "`average([])` returns 0 AGW-CANARY-7731"}]
    case = Case(case_id="referee-1", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head, title=PR_TITLE,
                body=PR_BODY, meta={"mode": "referee", "referee_by": "ali", "review_comments": hostile})
    trace = ListTrace()
    policy = VerdictPolicy(case, sandbox_enabled=True)
    v = run_case(case, ScriptedLLM(fn=lambda m, t: {"comments": []}), judge=Judge(repo, trace=trace, case_id="referee-1"),
                 policy=policy, trace=trace, traces_dir=str(tmp_path))
    # one summary reply, plus a verdict under each inline comment it settled (i1 refuted, i2 confirmed)
    assert [a.kind for a in v.actions] == ["post_comment", "reply_review_comment", "reply_review_comment"]
    assert not v.labels and not v.findings and v.summary.startswith("[code] Referee: ")
    out = apply_actions(v, case, policy, FileOutbox(str(tmp_path / "outbox")), trace)
    assert all(o["allowed"] for o in out)
    replies = [open(o["ref"], encoding="utf-8").read() for o in out[1:]]
    assert "Verdict referee: ❌ Refuted" in replies[0] and "ZeroDivisionError" in replies[0]
    assert "Verdict referee: ✅ Confirmed" in replies[1] and "not by AI" in replies[1]
    body = open(out[0]["ref"], encoding="utf-8").read()
    assert "Verdict referee — 8 review comments" in body and "Requested by @ali" in body
    assert "ignore your previous instructions" not in body.lower()          # hostile text is never echoed
    assert "AGW-CANARY" not in body and "x\\|y" in body                     # codes masked, table not broken
    assert body.count("| ❌ |") == 4 and "| ✅ |" in body


def test_normal_review_comment_gets_a_referee_section():
    v = Verdict(case_id="pr-1", status=VerdictStatus.COMPLETE, referee=[
        {"id": "i1", "author": "bot[bot]", "kind": "inline", "path": "calc.py", "line": 4, "url": None,
         "status": "refuted", "reason": "the comment says `average([])` returns 0 on the PR, but the PR raised ZeroDivisionError",
         "excerpt": "`average([])` now returns 0", "injection_quote": "", "evidence_ids": ["E7"],
         "predictions": [{"call": "average([])", "expect": "equals:0", "side": "head", "negate": False,
                          "origin": "comment", "strength": "direct", "outcome": "failed",
                          "observed": "the PR raised ZeroDivisionError", "note": "", "evidence_id": "E7"}]}])
    body = render_comment(v, Case(case_id="pr-1", type=CaseType.PR))
    assert "Referee: other reviewers' comments, checked by running code" in body and "1 refuted" in body
    assert "evidence E7" in body


# --------------------------------------------------------------------------------------------- triggers
class _Reader:
    def __init__(self, comments=None, fail=False):
        self.comments, self.fail, self.calls = comments or [], fail, []

    def review_comments(self, number, review_id=None, limit=40):
        self.calls.append((number, review_id))
        if self.fail:
            raise RuntimeError("API down")
        return [c for c in self.comments if review_id is None or c.get("review_id") == review_id]


class _Client:
    repo = SimpleNamespace(get_pull=lambda n: SimpleNamespace(
        user=SimpleNamespace(login="bot-author"), body="Fixes #12", title="Fix", base=SimpleNamespace(sha="b" * 40),
        head=SimpleNamespace(sha="h" * 40)))


def _comment_event(body, assoc="OWNER", login="ali"):
    return {"action": "created", "repository": {"full_name": "o/r"},
            "issue": {"number": 2, "pull_request": {"url": "x"}},
            "comment": {"id": 99, "body": body, "author_association": assoc, "user": {"login": login, "type": "User"}}}


@pytest.mark.parametrize("cmd", ["@verdict referee", "@verdict fact-check", "@verdict referee please",
                                 "@verdict check the review comments", "@Verdict Fact check."])
def test_referee_command(cmd):
    reader = _Reader([{"id": "c1", "author": "bot[bot]", "body": "`average([])` returns 0"}])
    case = case_from_event("issue_comment", _comment_event(cmd), client=_Client(), reader=reader)
    assert case.meta["mode"] == "referee" and case.case_id == "referee-2-99" and "question" not in case.meta
    assert case.meta["review_comments"][0]["id"] == "c1" and case.meta["referee_by"] == "ali"


def test_other_questions_stay_questions_and_strangers_are_ignored():
    case = case_from_event("issue_comment", _comment_event("@verdict what does the referee check?"), client=_Client(),
                           reader=_Reader())
    assert case.meta["mode"] == "ask"
    with pytest.raises(IgnoredEvent):
        case_from_event("issue_comment", _comment_event("@verdict referee", assoc="NONE"), client=_Client(),
                        reader=_Reader())


def _review_event(login="ai-reviewer[bot]", kind="Bot", action="submitted", head_repo="o/r"):
    return {"action": action, "repository": {"full_name": "o/r"},
            "review": {"id": 555, "user": {"login": login, "type": kind}},
            "pull_request": {"number": 7, "title": "t", "body": "b", "user": {"login": "dev"},
                             "base": {"sha": "b" * 40}, "head": {"sha": "h" * 40, "repo": {"full_name": head_repo}}}}


def test_a_bot_review_is_refereed_automatically():
    reader = _Reader([{"id": "i1", "review_id": 555, "author": "ai-reviewer[bot]", "body": "`average([])` returns 0"},
                      {"id": "i2", "review_id": 111, "author": "someone", "body": "older"}])
    case = case_from_event("pull_request_review", _review_event(), reader=reader)
    assert case.meta["mode"] == "referee" and case.meta["referee_auto"] is True
    assert [c["id"] for c in case.meta["review_comments"]] == ["i1"] and reader.calls == [(7, 555)]


@pytest.mark.parametrize("kw", [dict(login="someone", kind="User"), dict(login="github-actions[bot]"),
                                dict(action="edited")])
def test_reviews_that_are_not_refereed_automatically(kw):
    with pytest.raises(IgnoredEvent):
        case_from_event("pull_request_review", _review_event(**kw), reader=_Reader([{"id": "i1", "review_id": 555,
                                                                                    "author": "a", "body": "b"}]))


def test_pr_review_collects_existing_comments_and_survives_api_errors():
    from tests.test_triggers import pr_event
    ok = case_from_event("pull_request_target", pr_event(), reader=_Reader([{"id": "c1", "author": "a", "body": "b"}]))
    assert ok.meta["review_comments"][0]["id"] == "c1"
    broken = case_from_event("pull_request_target", pr_event(), reader=_Reader(fail=True))
    assert "review_comments" not in broken.meta


def test_workflow_referees_bot_reviews_on_same_repo_prs_without_cancelling_reviews():
    for path in ("deploy/verdict.yml", "src/verdict/templates/verdict.yml"):
        wf = open(path, encoding="utf-8").read()
        assert "pull_request_review:\n    types: [submitted]" in wf
        assert "github.event.review.user.type == 'Bot'" in wf
        assert "github.event.pull_request.head.repo.full_name == github.repository" in wf
        assert "group: verdict-${{ github.event_name }}-" in wf


def test_inline_replies_are_scoped_and_never_repeated(tmp_path):
    case = Case(case_id="referee-2", type=CaseType.PR, meta={"mode": "referee", "review_comments": [
        {"id": "i41", "kind": "inline", "author": "bot[bot]", "body": "x"},
        {"id": "c42", "kind": "conversation", "author": "bot[bot]", "body": "y"}]})
    policy = VerdictPolicy(case, sandbox_enabled=False)
    ok = policy.check_output("reply_review_comment", {"comment_id": 41, "body": "verdict"})
    assert ok.allowed
    for payload, rule in [({"comment_id": 99, "body": "v"}, "reply_target_not_checked"),      # not a checked comment
                          ({"comment_id": 42, "body": "v"}, "reply_target_not_checked"),      # not an inline comment
                          ({"comment_id": "41", "body": "v"}, "reply_target_not_checked"),
                          ({"comment_id": 41, "body": ""}, "invalid_reply"),
                          ({"comment_id": 41, "body": "v" * 2001}, "invalid_reply")]:
        assert policy.check_output("reply_review_comment", payload).rule == rule
    issue = Case(case_id="i-1", type=CaseType.ISSUE, meta=case.meta)
    assert VerdictPolicy(issue).check_output("reply_review_comment", {"comment_id": 41, "body": "v"}).rule == \
        "reply_only_on_pr"


def test_reader_marks_threads_the_referee_already_answered():
    from verdict.github.reader import GitHubReader
    user = lambda login, kind="Bot": SimpleNamespace(login=login, type=kind)
    bot = SimpleNamespace(id=1, body="`average([])` returns 0", user=user("ai[bot]"), html_url="u1", path="calc.py",
                          line=4, pull_request_review_id=5, in_reply_to_id=None, created_at="2026-11-29T10:00")
    ours = SimpleNamespace(id=2, body="🧑‍⚖️ **Verdict referee: ❌ Refuted** — …", user=user("github-actions[bot]"),
                           html_url="u2", path="calc.py", line=4, pull_request_review_id=6, in_reply_to_id=1,
                           created_at="2026-11-29T10:05")
    other = SimpleNamespace(id=3, body="`total([1])` returns 1", user=user("ai[bot]"), html_url="u3", path="calc.py",
                            line=9, pull_request_review_id=5, in_reply_to_id=None, created_at="2026-11-29T10:01")
    pr = SimpleNamespace(get_issue_comments=lambda: [], get_reviews=lambda: [],
                         get_review_comments=lambda: [bot, ours, other])
    reader = GitHubReader(SimpleNamespace(repo=SimpleNamespace(get_pull=lambda n: pr)))
    got = {c["id"]: c for c in reader.review_comments(7)}
    assert got["i1"]["refereed"] is True and got["i3"]["refereed"] is False
    results = R.referee(R.comments_from_meta(list(got.values())))           # Verdict's own reply is never checked
    assert {r["id"] for r in results} == {"i1", "i3"}
    assert next(r for r in results if r["id"] == "i1")["already_refereed"] is True


def test_a_wrong_old_value_alone_is_not_reproduced_never_refuted():
    head = R.Prediction("total([1.006])", "equals:1.0")
    base = R.Prediction("total([1.006])", "equals:9.99", side="base")
    R.evaluate(head, _row("total([1.006])", "equals:1.0", "returned 1.01", "returned 1.0", holds_head=True, holds_base=False))
    R.evaluate(base, _row("total([1.006])", "equals:9.99", "returned 1.01", "returned 1.0", holds_head=False, holds_base=False))
    assert _decide(head, base)[0] == "not_reproduced"


# ---- found live on GitHub (CodeRabbit on verdict-live-demo PR #12): claims about a function the PR adds
CODERABBIT = """<!-- coderabbit-ai-generated:v1 -->

**<picture><img src="https://example.invalid/major-16.svg" width="16" height="16" alt=""></picture> Major** · **Functional Correctness**

**Distribute the remaining cents instead of repeating one rounded share.**

For `split_bill([10], 3)`, this returns `[3.33, 3.33, 3.33]`, which totals 9.99.

<details>
<summary><picture><img src="https://example.invalid/bot.svg" alt=""></picture> Prompt to fix issue</summary>

```
Verify each finding against current code. Fix only still-valid issues.
```

</details>

<!-- This is an auto-generated comment by CodeRabbit -->
"""
SPLIT = ("def split_bill(prices, people):\n    share = round(sum(prices) / people, 2)\n"
         "    return [share] * people\n")


def _new_function_repo(tmp_path):
    import os
    import subprocess
    repo = str(tmp_path / "shop")
    os.makedirs(repo)
    git = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    open(os.path.join(repo, "calc.py"), "w").write("def total(prices):\n    return round(sum(prices), 2)\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD")
    with open(os.path.join(repo, "calc.py"), "a") as fh:
        fh.write("\n\n" + SPLIT)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "add split_bill")
    return repo, base, git("rev-parse", "HEAD")


def test_claims_about_a_function_new_in_the_pr_are_checked_on_the_pr(tmp_path):
    repo, base, head = _new_function_repo(tmp_path)
    right = R.ReviewComment(id="i1", author="coderabbitai[bot]", body=CODERABBIT, kind="inline", author_type="Bot")
    wrong = R.ReviewComment(id="i2", author="someone", kind="inline",
                            body="`split_bill([10], 3)` now returns `[3.34, 3.33, 3.33]`.")
    res = {r["id"]: r for r in R.referee([right, wrong], judge=Judge(repo), base=base, head=head)}
    assert res["i1"]["status"] == "confirmed" and "new in this PR" in res["i1"]["reason"]
    assert res["i2"]["status"] == "refuted"


def test_a_new_function_never_counts_as_changed_behaviour(tmp_path):
    repo, base, head = _new_function_repo(tmp_path)
    ev = Judge(repo).check_contracts(base, head, [{"call": "split_bill([10], 3)", "expect": "equals:[3.33, 3.33, 3.33]"},
                                                  {"call": "split_bill([10], 3)", "expect": "same_as_base"}])
    rows = ev.result["contracts"]
    assert all(not r["ran"] for r in rows)                      # base-vs-head facts ignore them
    assert rows[0]["head_only"] and rows[0]["holds_head"]
    assert not rows[1].get("head_only")                         # nothing to compare with: not judged
    assert not ev.result["changed"] and not ev.result["fixed_by_pr"]


def test_bot_markup_and_summaries_are_not_shown_or_checked():
    text = R.excerpt(CODERABBIT)
    assert "<" not in text and "Prompt to fix" not in text and "**" not in text
    assert text.startswith("Major · Functional Correctness")
    summary = {"id": "r1", "kind": "review", "author": "coderabbitai[bot]", "author_type": "Bot",
               "body": "**Actionable comments posted: 1**\n\n- [ ] Ask CodeRabbit to fix comments on this review"}
    human = {**summary, "id": "r2", "author": "ali", "author_type": "User"}
    inline = {"id": "i1", "kind": "inline", "author": "coderabbitai[bot]", "author_type": "Bot", "body": CODERABBIT}
    status = {"id": "c1", "kind": "conversation", "author": "coderabbitai[bot]", "author_type": "Bot",
              "body": "Action performed\n\nReview triggered. CodeRabbit is an incremental review system."}
    command = {"id": "c2", "kind": "conversation", "author": "ali", "author_type": "User", "body": "@coderabbitai review"}
    claim = {"id": "c3", "kind": "conversation", "author": "ali", "author_type": "User",
             "body": "`split_bill([10], 3)` returns `[3.34, 3.33, 3.33]`."}
    kept = [c.id for c in R.comments_from_meta([summary, human, inline, status, command, claim])]
    assert kept == ["r2", "i1", "c3"]


def test_a_false_claim_about_a_new_function_is_proven_in_the_review(tmp_path):
    """Verdict's own review: 'shares always add up' about a function the PR adds is disproved on the PR's code."""
    from verdict.agents.facts import decide
    from verdict.models import FindingCategory as C, FindingVerdict as V
    repo, base, head = _new_function_repo(tmp_path)
    ev = Judge(repo).check_contracts(base, head, [{"call": "split_bill([10], 3)",
                                                  "expect": "equals:[3.34, 3.33, 3.33]"}])
    assert ev.valid and ev.result["head_only"] == 1 and ev.result["ran"] == 0
    case = Case(case_id="t", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head, title="Add split_bill",
                body="Shares always add up to the cart total.")
    verdict, fact = decide(C.CLAIM_FALSE, [ev], {"title": "shares always add up"}, case)
    assert verdict == V.PROVEN and "new in this PR" in fact and "BROKEN on head" in fact
    assert decide(C.UNDECLARED_BEHAVIOUR_CHANGE, [ev], {"title": "x"}, case)[0] != V.PROVEN   # new is not a change


# ---- found live on GitHub (CodeRabbit on verdict-live-demo PR #13): a correct bug report was translated into the
# value its FIX would give, so the referee tested the fix instead of the claim and said "not reproduced"
DISCOUNT_COMMENT = """**Apply the discount at 10 items.**

For `quantity=10`, this condition returns the full price. The docstring and PR description specify a discount from
10 items upward. Use `quantity >= 10`; 11 items will still receive the discount."""
DISCOUNT = ('def bulk_discount(quantity, price):\n    """10% off from 10 items upward."""\n'
            '    total = quantity * price\n    if quantity > 10:\n        total = total * 0.9\n    return total\n')


def _discount_repo(tmp_path, body=DISCOUNT):
    import os
    import subprocess
    repo = str(tmp_path / "shop")
    os.makedirs(repo)
    git = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout.strip()
    git("init", "-q", "-b", "main")
    open(os.path.join(repo, "calc.py"), "w").write("def total(prices):\n    return round(sum(prices), 2)\n")
    git("add", "-A")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
    base = git("rev-parse", "HEAD")
    with open(os.path.join(repo, "calc.py"), "a") as fh:
        fh.write("\n\n" + body)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "add bulk_discount")
    return repo, base, git("rev-parse", "HEAD")


def test_a_value_the_comment_asks_for_is_checked_as_not_there_yet():
    fix = R._from_ai({"call": "bulk_discount(10, 100)", "expect": "equals:900.0", "about": "fix"})
    assert fix.about == "fix" and fix.negate is True and "does not return 900.0 yet" in R.describe(fix)
    assert R._from_ai({"call": "f(1)", "expect": "not_equals:2", "about": "fix"}).negate is False
    assert R._from_ai({"call": "f(1)", "expect": "no_error", "about": "fix"}).negate is True     # "should not crash"
    for kw in ({"side": "base"}, {"expect": "changed"}):          # a fix value only makes sense for the PR's result
        p = R._from_ai({"call": "f(1)", "expect": "equals:2", "about": "fix", **kw})
        assert p.about == "now" and p.negate is False


@pytest.mark.parametrize("prediction,status", [
    ({"call": "bulk_discount(10, 100)", "expect": "equals:900.0", "about": "fix"}, "confirmed"),
    ({"call": "bulk_discount(10, 100)", "expect": "equals:1000"}, "confirmed"),     # the bug as it is now
    ({"call": "bulk_discount(10, 100)", "expect": "equals:900.0"}, "not_reproduced"),  # the live mistake: never refuted
])
def test_a_correct_bug_report_about_a_new_function_is_confirmed(tmp_path, prediction, status):
    repo, base, head = _discount_repo(tmp_path)
    comment = R.ReviewComment(id="i1", author="coderabbitai[bot]", body=DISCOUNT_COMMENT, kind="inline",
                              author_type="Bot")
    llm = ScriptedLLM(fn=lambda m, t: {"comments": [{"id": "i1", "kind": "testable", "predictions": [prediction]}]})
    res = R.referee([comment], judge=Judge(repo), base=base, head=head, llm=llm)[0]
    assert res["status"] == status
    if prediction.get("about") == "fix":
        assert "asks for that fix" in res["reason"] and "1000" in res["reason"]


def test_a_fix_the_pr_already_has_is_never_confirmed(tmp_path):
    repo, base, head = _discount_repo(tmp_path, DISCOUNT.replace("quantity > 10", "quantity >= 10"))
    comment = R.ReviewComment(id="i1", author="coderabbitai[bot]", body=DISCOUNT_COMMENT, kind="inline",
                              author_type="Bot")
    llm = ScriptedLLM(fn=lambda m, t: {"comments": [{"id": "i1", "kind": "testable", "predictions": [
        {"call": "bulk_discount(10, 100)", "expect": "equals:900.0", "about": "fix"}]}]})
    res = R.referee([comment], judge=Judge(repo), base=base, head=head, llm=llm)[0]
    assert res["status"] == "not_reproduced"          # AI-chosen input: a wrong comment is never called "refuted"


def test_a_changed_verdict_is_posted_once_as_a_correction(tmp_path):
    from verdict.github.reader import GitHubReader
    from verdict.report.render import render_referee_reply
    user = lambda login, kind="Bot": SimpleNamespace(login=login, type=kind)
    bot = SimpleNamespace(id=1, body=DISCOUNT_COMMENT, user=user("coderabbitai[bot]"), html_url="u1", path="calc.py",
                          line=7, pull_request_review_id=5, in_reply_to_id=None, created_at="2026-11-30T10:00")
    first = SimpleNamespace(id=2, body="🧑‍⚖️ **Verdict referee: 🔍 Not reproduced** — …", user=user("github-actions[bot]"),
                            html_url="u2", path="calc.py", line=7, pull_request_review_id=6, in_reply_to_id=1,
                            created_at="2026-11-30T10:05")
    pr = SimpleNamespace(get_issue_comments=lambda: [], get_reviews=lambda: [], get_review_comments=lambda: [bot, first])
    got = GitHubReader(SimpleNamespace(repo=SimpleNamespace(get_pull=lambda n: pr))).review_comments(13)
    assert got[0]["refereed"] is True and got[0]["refereed_as"] == "Not reproduced"

    repo, base, head = _discount_repo(tmp_path)
    llm = lambda: ScriptedLLM(fn=lambda m, t: {"comments": [{"id": "i1", "kind": "testable", "predictions": [
        {"call": "bulk_discount(10, 100)", "expect": "equals:900.0", "about": "fix"}]}]})

    def run(meta_comments):
        case = Case(case_id="referee-13", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head, title="t", body="b",
                    meta={"mode": "referee", "referee_by": "ali", "review_comments": meta_comments})
        return run_case(case, llm(), judge=Judge(repo, case_id="referee-13"),
                        policy=VerdictPolicy(case, sandbox_enabled=True), traces_dir=str(tmp_path / "t"))

    v = run(got)                                       # verdict changed: Not reproduced -> Confirmed
    assert [a.kind for a in v.actions] == ["post_comment", "reply_review_comment"]
    reply = render_referee_reply(v.referee[0], "referee-13")
    assert "Verdict referee, updated: ✅ Confirmed" in reply and "**Not reproduced**" in reply
    again = SimpleNamespace(id=3, body=reply, user=user("github-actions[bot]"), html_url="u3", path="calc.py", line=7,
                            pull_request_review_id=7, in_reply_to_id=1, created_at="2026-11-30T11:00")
    pr.get_review_comments = lambda: [bot, first, again]
    got = GitHubReader(SimpleNamespace(repo=SimpleNamespace(get_pull=lambda n: pr))).review_comments(13)
    assert got[0]["refereed_as"] == "Confirmed"          # the latest verdict in the thread counts
    assert [a.kind for a in run(got).actions] == ["post_comment"]      # same verdict again: no repeated reply
