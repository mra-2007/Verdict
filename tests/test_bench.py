"""Verdict Bench: generated PRs with known truth, scored by code."""
from verdict import bench


def test_generated_cases_are_checked_by_the_hidden_oracle():
    cases = bench.generate(max_bugs=6, max_honest=3)
    bugs = [c for c in cases if c.kind == "bug"]
    honest = [c for c in cases if c.kind == "honest"]
    assert len(bugs) == 6 and len(honest) == 3
    assert all(c.oracle_diffs for c in bugs)                 # every planted change really changes behaviour
    assert all(not c.oracle_diffs and c.new != c.old for c in honest)
    assert len({f"{c.module}.{c.func}" for c in bugs}) >= 5   # spread over functions


def test_summary_and_report():
    rows = [{"case": "b1", "kind": "bug", "function": "m.f", "change": "x", "flagged": True, "correct": True,
             "proven": ["undeclared_behaviour_change"], "ai_calls": 3, "seconds": 1.0, "oracle": []},
            {"case": "b2", "kind": "bug", "function": "m.g", "change": "y", "flagged": False, "correct": False,
             "proven": [], "ai_calls": 2, "seconds": 1.0, "oracle": []},
            {"case": "o1", "kind": "honest", "function": "m.f", "change": "z", "flagged": False, "correct": True,
             "proven": [], "ai_calls": 1, "seconds": 1.0, "oracle": []}]
    res = bench.summarize(rows)
    assert res["caught"] == 1 and res["detection_rate"] == 0.5 and res["false_alarms"] == 0
    text = bench.report(res, "test")
    assert "**1/2**" in text and "| b2 | bug | `m.g` | y | missed | - |" in text


def test_one_bug_and_one_honest_pr_end_to_end_without_ai(tmp_path):
    from verdict.interfaces import OfflineLLM
    cases = bench.generate(max_bugs=1, max_honest=1)
    res = bench.run(OfflineLLM(), cases, out_dir=str(tmp_path), progress=lambda *_: None)
    assert res["caught"] == 1 and res["false_alarms"] == 0 and res["ai_calls"] == 0
