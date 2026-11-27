"""Skeptic: an independent agent challenges the draft; code settles each objection by experiment."""
from __future__ import annotations

import json
from typing import Any

from ..models import Doubt, Finding, FindingVerdict as V, Objection, TraceEvent, TraceType
from .board import HypothesisBoard
from .loop import AgentDeps, AgentLoop
from .tools import ToolError
from .untrusted import clean, quote_present

MAX_EXPERIMENTS_PER_ROUND = 4
EXPERIMENT_TOOLS = {"rerun", "run_tests", "compare_before_after"}


def _context(findings: list[Finding], deps: AgentDeps) -> str:
    rows = []
    for f in findings:
        evs = [deps.toolbox.ev_view(e) for e in (deps.toolbox.evidence(i) for i in f.evidence_ids) if e]
        rows.append({"finding_id": f.finding_id, "category": f.category.value, "verdict": f.verdict.value,
                     "title": f.title, "fact": f.fact, "assessment": f.assessment,
                     "evidence": [{k: v for k, v in e.items() if k != "output_excerpt"} for e in evs]})
    return "DRAFT FINDINGS:\n" + json.dumps(rows, indent=1, default=str)[:9000]


def run_skeptic(findings: list[Finding], deps: AgentDeps, case_text: str, round_no: int,
                counter: list[int]) -> list[Objection]:
    """Run one Skeptic round over contestable findings; mutate them in place; return objections."""
    contestable = [f for f in findings if f.verdict in (V.PROVEN, V.DISPROVEN)
                   and f.category.value not in ("injection_attempt", "secret_exposure", "issue_triage")]
    if not contestable:
        return []
    loop = AgentLoop("skeptic", f"Challenge these findings (round {round_no}).",
                     _context(contestable, deps), deps, HypothesisBoard(), max_steps=4)
    outcome = loop.run()
    by_id = {f.finding_id: f for f in contestable}
    objections: list[Objection] = []
    experiments = 0
    for raw in outcome.objections:
        fid = str(raw.get("finding_id", ""))
        if fid not in by_id:
            continue
        try:
            doubt = Doubt(str(raw.get("doubt", "")))
        except ValueError:
            continue
        counter[0] += 1
        obj = Objection(objection_id=f"O{counter[0]}", finding_id=fid, doubt=doubt,
                        reason=clean(str(raw.get("reason", "")), 300),
                        required_experiment=raw.get("required_experiment") or {})
        finding = by_id[fid]
        if doubt == Doubt.INTENDED_CHANGE:
            quote = str(raw.get("quote") or "")
            obj.outcome = "sustained" if quote_present(quote, case_text) else "overruled"
        elif doubt == Doubt.WORDING_OVERCLAIMS:
            obj.outcome = "not_testable"
            finding.confidence = round(min(finding.confidence, 0.6), 2)
        else:
            exp = obj.required_experiment if isinstance(obj.required_experiment, dict) else {}
            kind = str(exp.get("kind", ""))
            if kind not in EXPERIMENT_TOOLS or experiments >= MAX_EXPERIMENTS_PER_ROUND or not exp.get("test"):
                obj.outcome = "not_testable"
            else:
                experiments += 1
                try:
                    view = deps.toolbox.call(kind, {k: v for k, v in exp.items() if k != "kind"})
                    obj.evidence_id = view.get("evidence_id")
                    obj.outcome = _settle(doubt, kind, view, finding)
                    if obj.evidence_id:
                        finding.evidence_ids.append(obj.evidence_id)
                except (ToolError, KeyError, ValueError, TypeError) as exc:
                    obj.outcome = "not_testable"
                    obj.reason += f" (experiment failed: {clean(str(exc), 120)})"
        if obj.outcome == "sustained":
            finding.verdict = V.INCONCLUSIVE
            finding.assessment += f" [Skeptic objection {obj.objection_id} sustained: {obj.doubt.value}]"
        finding.objections.append(f"{obj.objection_id} {obj.doubt.value}: {obj.outcome}")
        objections.append(obj)
        deps.trace.emit(TraceEvent(case_id=deps.case_id, actor="skeptic", type=TraceType.OBJECTION,
                                   data=obj.model_dump(mode="json")))
    return objections


def _settle(doubt: Doubt, kind: str, view: dict[str, Any], finding: Finding) -> str:
    """Code decides the objection from the experiment result."""
    r = view.get("result", {})
    if not view.get("valid", False):
        return "not_testable"
    if kind == "rerun":
        if doubt == Doubt.FLAKY:
            return "sustained" if r.get("flaky") else "overruled"
        # environment doubt with a rerun under another env: passing everywhere means env-dependent
        return "sustained" if r.get("passes") == r.get("n") else "overruled"
    if kind == "compare_before_after":
        return "overruled" if r.get("stable") else "sustained"
    if kind == "run_tests":
        if doubt in (Doubt.ENVIRONMENT, Doubt.FLAKY):
            return "sustained" if r.get("status") == "pass" else "overruled"
        return "overruled"
    return "not_testable"
