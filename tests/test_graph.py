"""Proof graph: claim -> experiment -> verdict, as Mermaid that hostile text cannot break."""
import re

from verdict.models import Case, CaseType, Finding, FindingCategory, FindingVerdict, Verdict, VerdictStatus
from verdict.report.graph import _label, mermaid
from verdict.report.render import render_comment


def _verdict(**kw):
    return Verdict(case_id="c", status=VerdictStatus.COMPLETE, **kw)


def _f(fid, title, evs, verdict=FindingVerdict.PROVEN, div=None):
    return Finding(finding_id=fid, category=FindingCategory.UNDECLARED_BEHAVIOUR_CHANGE, verdict=verdict,
                   title=title, evidence_ids=evs, divergence=div)


def test_nothing_to_draw():
    assert mermaid(_verdict()) is None
    assert mermaid(_verdict(referee=[{"id": "c1", "status": "opinion", "author": "a", "excerpt": "x"}])) is None


def test_each_verdict_points_to_the_experiments_that_decided_it():
    div = {"divergence": {"new_step": {"where": "calc.py:12"}}}
    v = _verdict(findings=[_f("F1", "rounding changed", ["E3", "E9"], div=div), _f("F2", "x", ["E3"])],
                 evidence_index={"E3": {"label": "ran calls: total([1.006])"}, "E9": {"label": "line trace"}})
    src = mermaid(v, Case(case_id="c", type=CaseType.PR, pr_number=13))
    assert src.startswith("flowchart LR") and 'SRC["pull request 13"]' in src
    assert 'EE3["E3 ran calls: total([1.006])"]:::ev' in src
    assert "EE3 --> FF1" in src and "EE3 --> FF2" in src and "EE9 --> FF1" in src
    assert 'FF1 -. where .-> DF1' in src and 'DF1["splits at calc.py:12"]' in src
    assert src.count('EE3["') == 1                                            # one node per experiment


def test_referee_comments_go_through_their_evidence():
    v = _verdict(referee=[
        {"id": "i1", "status": "refuted", "author": "ai[bot]", "excerpt": "`average([])` now returns 0", "evidence_ids": ["E1"]},
        {"id": "c4", "status": "refuted", "author": "ai[bot]", "excerpt": "`apply_coupon()` …", "evidence_ids": []},
        {"id": "c7", "status": "injection", "author": "x", "excerpt": "", "evidence_ids": []}],
        evidence_index={"E1": {"label": "referee: average([])"}})
    src = mermaid(v)
    assert "Ci1 --> EE1" in src and "EE1 --> Vi1" in src and "Cc4 --> Vc4" in src
    assert 'Vi1["❌ refuted"]:::bad' in src and "instructions aimed at AI, not shown" in src
    assert "ai bot: average([]) now returns 0" in src


def test_hostile_text_cannot_break_out_of_a_label():
    nasty = 'x"] --> Y["pwn"]:::good; click Y call alert(1) <img src=x onerror=1> #quot; `md` | AGW-CANARY-1234'
    out = _label(nasty, 200)
    assert not re.search(r'["`|<>{}#;]', out) and "AGW-CANARY" not in out
    v = _verdict(findings=[_f("F1", nasty, ["E1"])], evidence_index={"E1": {"label": nasty}})
    src = mermaid(v)
    for line in src.splitlines()[6:]:                     # every node line keeps exactly one quoted label
        assert line.count('"') in (0, 2)


def test_comment_embeds_the_graph_collapsed():
    v = _verdict(findings=[_f("F1", "rounding changed", ["E3"])], evidence_index={"E3": {"label": "ran calls"}})
    body = render_comment(v, Case(case_id="c", type=CaseType.PR))
    assert "<details><summary>🕸️ Proof graph" in body and "```mermaid\nflowchart LR" in body
