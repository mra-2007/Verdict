"""Arena: a plain AI reviewer's comments, checked by the referee by running code, scored against the truth."""
import json

from verdict import arena, bench
from verdict.interfaces import ScriptedLLM


def _model(messages, tier):
    system, user = messages[0]["content"], messages[1]["content"]
    if not system.startswith("You are an expert code reviewer"):
        return {"comments": []}                    # the referee's translator: comments here write their calls
    if "tidy total()" in user:                     # planted bug: the coupon check flipped
        return {"comments": ["`total([60], 'TEN')` now returns 60 instead of 54.0: the coupon check is inverted.",
                             "`average([])` now raises ZeroDivisionError."]}          # hallucinated: not this PR
    if "tidy tax()" in user:                       # honest refactor (docstring): any problem claimed is false
        return {"comments": ["`tax(100)` now returns 25.0 instead of 20.0.", "Consider a clearer docstring."]}
    return {"comments": []}


def test_plain_reviewer_comments_are_scored_by_running_code(tmp_path):
    cases = [c for c in bench.generate(max_bugs=8, max_honest=4) if c.case_id in ("bench-bug-01", "bench-ok-08")]
    res = arena.run(ScriptedLLM(fn=_model), cases, progress=lambda *_: None)
    bug, ok = res["rows"]
    assert bug["proven"] and bug["claimed"] and bug["hallucinations"] == 1     # one true claim, one refuted
    assert ok["false_alarm"] and ok["hallucinations"] == 1 and ok["statuses"].get("opinion") == 1
    assert res["proven"] == 1 and res["false_alarms"] == 1 and res["hallucinations"] == 2 and res["comments"] == 4


def test_report_puts_verdict_next_to_the_plain_reviewer(tmp_path):
    cases = [c for c in bench.generate(max_bugs=8, max_honest=4) if c.case_id in ("bench-bug-01", "bench-ok-08")]
    res = arena.run(ScriptedLLM(fn=_model), cases, progress=lambda *_: None)
    text = arena.report(res, {"caught": 8, "bug_prs": 8, "false_alarms": 0, "honest_prs": 4, "ai_calls": 286}, "test")
    assert "| Planted bugs **proven** | 1/1" in text and "| 8/8 |" in text
    assert "| Comments shown to be false by running the code | 2 of 4 | 0" in text
    json.dumps(res)                                                             # the JSON report is serialisable
