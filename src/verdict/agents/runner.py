"""Runs one case end to end: triage -> Lead (+ sub-agents) -> facts -> Skeptic -> Verdict.

The Reporter (teammate) renders the returned Verdict and executes its actions
through the Policy gate. This module never posts anything itself.
"""
from __future__ import annotations

import json
import re
import os
from typing import Any

from .. import prompts
from ..judge import gitops
from ..judge.gitops import worktree as gitops_worktree
from ..interfaces import BasicPolicy, LLMClient, ListTrace, PolicyGate, TraceSink
from ..models import (Case, CaseType, Depth, EvidenceKind, Finding, FindingCategory as C, FindingVerdict as V,
                      OutputAction, TraceEvent, TraceType, Verdict, VerdictStatus, sha256_text)
from .board import HypothesisBoard
from .budget import BudgetTracker
from .facts import build_finding, dedupe, describe as describe_ev
from .loop import AgentDeps, AgentLoop, parse_action
from .skeptic import run_skeptic
from .tools import Toolbox
from .triage import budget_for, triage_issue, triage_pr
from .untrusted import clean, find_injections, redact_obj, redact_secrets, wrap

SUBAGENTS_FOR = {
    CaseType.PR: {"quick": ["polygraph"], "standard": ["polygraph", "nemesis"], "deep": ["polygraph", "nemesis"]},
    CaseType.BUILD_FAILURE: {"*": ["build_doctor"]},
    CaseType.INCIDENT: {"*": ["incident_responder"]},
}
TEST_SCOPE_MIN_FILES = 40          # fewer test files than this: always run the full suite
SUBAGENT_STEPS = {"polygraph": 14, "nemesis": 14, "build_doctor": 14, "incident_responder": 14}
MAX_DISPATCH_PER_AGENT = 2


class CaseRunner:
    def __init__(self, case: Case, llm: LLMClient, judge=None, policy: PolicyGate | None = None,
                 trace: TraceSink | None = None, clerk=None, traces_dir: str = "traces"):
        self.case = case
        self.llm = llm
        self.judge = judge
        if judge is not None and not judge.case_id:
            judge.case_id = case.case_id
        self.policy = policy or BasicPolicy()
        self.trace = trace or ListTrace()
        if judge is not None and judge.trace is None:
            judge.trace = self.trace
        if judge is not None and hasattr(judge.sandbox, "stop_check"):
            # kill switch reaches into running tests, not just between agent steps
            judge.sandbox.stop_check = lambda: self.policy.kill_switch_active(case.case_id)
        self.toolbox = Toolbox(case, judge=judge, trace=self.trace, clerk=clerk)
        if getattr(llm, "embed_model", None):
            self.toolbox.embedder = llm.embed      # semantic code search (optional, falls back to BM25)
        self.traces_dir = traces_dir
        self.raw_findings: list[dict[str, Any]] = []
        self.dispatch_count: dict[str, int] = {}
        self.boards: dict[str, HypothesisBoard] = {}
        self.stop_reasons: list[str] = []
        self.deps: AgentDeps | None = None

    # ------------------------------------------------------------------ context slices
    def _case_context(self, role: str) -> str:
        c = self.case
        parts = [f"case_id={c.case_id} type={c.type.value} repo={c.repo} base={c.base_ref} head={c.head_ref}"
                 f" language={c.language or 'auto'} checkout={'yes' if self.judge else 'no (text-only)'}"]
        if c.meta.get("last_green"):
            parts.append(f"last_green={c.meta['last_green']}")
        if c.type in (CaseType.PR, CaseType.ISSUE) and role != "build_doctor":
            parts.append("PR/issue text:\n" + wrap(f"{c.title}\n\n{c.body}", "pr_body", 4000))
        if c.ci_log and role in ("lead", "build_doctor", "skeptic"):
            parts.append("CI log excerpt:\n" + wrap(c.ci_log[-4000:], "ci_log", 4000))
        if c.alert and role in ("lead", "incident_responder"):
            parts.append("Alert:\n" + wrap(c.alert.model_dump_json(), "alert", 2000))
        if c.type == CaseType.PR and role in ("polygraph", "nemesis", "answerer"):
            linked = c.meta.get("linked_issue")
            if linked:
                parts.append("Linked issue:\n" + wrap(json.dumps(linked, default=str)[:1500], "issue_body", 1500))
            try:
                diff = self.toolbox.call("get_diff", {}).get("diff", "")
            except Exception:
                diff = ""
            if diff:
                cut = diff[:3000]
                parts.append("Diff (first 3000 characters; get_diff/read_file for more):\n" + wrap(cut, "diff", 3000)
                             + ("\n[diff truncated]" if len(diff) > len(cut) else ""))
                parts.append("The PR text, linked issue and diff are above: do not spend steps on get_pr / get_issue / "
                             "get_diff unless the diff was truncated.")
        graph = self._graph_text() if role in ("lead", "polygraph", "nemesis", "build_doctor",
                                                "incident_responder", "answerer") else ""
        if graph:
            parts.append(graph)
        if getattr(self, "baseline_text", "") and role in ("lead", "polygraph", "nemesis", "skeptic", "build_doctor",
                                                           "incident_responder"):
            parts.append("BASELINE CHECKS ALREADY RUN BY CODE (cite these evidence ids; do not repeat them):\n"
                         + self.baseline_text)
        if role == "lead":
            depth_key = c.depth.value if c.type == CaseType.PR else "*"
            allowed = SUBAGENTS_FOR.get(c.type, {}).get(depth_key, [])
            parts.append(f"Allowed sub-agents for this case: {', '.join(allowed) or 'none'}")
            if self.triage:
                parts.append(f"Triage: {json.dumps({k: v for k, v in self.triage.items() if k != 'metrics'}, default=str)[:800]}")
                if self.triage.get("metrics"):
                    parts.append(f"Diff metrics (code): {json.dumps(self.triage['metrics'], default=str)[:800]}")
        return "\n\n".join(parts)

    # ------------------------------------------------------------------ dispatch
    def _dispatch(self, name: str, goal: str) -> list[dict[str, Any]]:
        depth_key = self.case.depth.value if self.case.type == CaseType.PR else "*"
        allowed = SUBAGENTS_FOR.get(self.case.type, {}).get(depth_key, [])
        if name not in allowed:
            return [{"subagent": name, "stopped": "not_allowed_for_this_case", "steps": 0, "note": "choose an allowed sub-agent"}]
        self.dispatch_count[name] = self.dispatch_count.get(name, 0) + 1
        if self.dispatch_count[name] > MAX_DISPATCH_PER_AGENT:
            return [{"subagent": name, "stopped": "dispatch_limit_reached", "steps": 0, "note": "do the checks yourself or finish"}]
        board = HypothesisBoard()
        self.boards[f"{name}#{self.dispatch_count[name]}"] = board
        context = self._case_context(name)
        if name == "nemesis" and not getattr(self, "_council_done", False):
            self._council_done = True
            council = self._attack_council()
            if council:
                context += "\n\n" + council
        loop = AgentLoop(name, clean(goal, 500) or f"Investigate as {name}.", context, self.deps,
                         board, max_steps=SUBAGENT_STEPS.get(name, 12))
        outcome = loop.run()
        self.stop_reasons.append(f"{name}:{outcome.stop_reason}")
        self.raw_findings.extend(outcome.findings)
        # preview with code-built facts so the Lead sees what was actually proven
        preview = []
        for i, raw in enumerate(outcome.findings, 1):
            f = build_finding(raw, f"{name}-{i}", self.toolbox, self.case)
            if f:
                preview.append(f.model_dump(mode="json"))
        return [{"subagent": name, "stopped": outcome.stop_reason, "steps": outcome.steps,
                 "note": ("the sub-agent could not run because the AI model was unavailable; do the most important "
                          "checks yourself or finish" if outcome.stop_reason == "llm_unavailable" and not preview
                          else "")}] + preview

    # ------------------------------------------------------------------ coverage guarantees
    def _guarantee_subagents(self, lead_outcome, tracker) -> None:
        """A full PR review always gets Nemesis. The Lead still chooses order and extra work; code only makes
        sure the required attacker was not skipped (logged as a runner dispatch, not hidden)."""
        c = self.case
        if c.type != CaseType.PR or lead_outcome.stop_reason in ("llm_unavailable", "kill_switch"):
            return
        required = SUBAGENTS_FOR[CaseType.PR].get(c.depth.value, [])
        for name in ("nemesis",):
            if name in required and not self.dispatch_count.get(name) and not tracker.exceeded():
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="runner", type=TraceType.DISPATCH,
                                           data={"subagent": name, "guaranteed": True,
                                                 "reason": f"required for {c.depth.value} PR reviews; the Lead did not send it"}))
                self._dispatch(name, "Try to break this change: write contracts (same_as_base) for edge cases of the "
                                     "changed functions, then report proven behaviour changes.")

    def _set_test_scope(self) -> None:
        """Big repositories: run only the test files the change can reach (code graph) wherever an experiment
        would run the whole suite. Small repositories keep the full suite. Every result says which it used."""
        j = self.judge
        if j is None or getattr(j.adapter, "name", "") != "python":
            return
        try:        # if the full suite turns out too slow, the judge falls back to tests importing these files
            if self.case.base_ref:
                j.changed_hint = list(j.changed_source_lines(self.case.base_ref, self.case.head_ref or "HEAD"))
        except Exception:
            pass
        try:
            imp = self.toolbox.impact_report()
            g = self.toolbox.graph("head")
        except Exception:
            return
        test_files = {f.file for f in g.funcs.values() if f.is_test}
        if len(test_files) < TEST_SCOPE_MIN_FILES or not imp.get("tests"):
            return
        chosen = sorted({g.funcs[t].file for t in imp["tests"] if t in g.funcs})
        base = self.case.base_ref or self.case.meta.get("last_green")
        try:
            chosen += [f for f in j.changed_source_lines(base, self.case.head_ref or "HEAD")
                       if f in test_files and f not in chosen] if base else []
        except Exception:
            pass
        if not chosen:
            return
        j.test_scope = chosen
        j.scope_note = f"affected test files ({len(chosen)} of {len(test_files)}, chosen by the code graph)"
        self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="codegraph", type=TraceType.TOOL_CALL,
                                   data={"tool": "test_selection", "files": chosen[:30], "of": len(test_files)}))

    def _graph_text(self) -> str:
        """Code graph around the change (code, no AI), computed once per case: GraphRAG-style context so agents
        on a big repository look at the right functions instead of reading files at random."""
        if hasattr(self, "_graph_cache"):
            return self._graph_cache
        self._graph_cache = ""
        if self.judge is None:
            return ""
        repo_map = self._repo_map_text()
        if getattr(self.judge.adapter, "name", "") != "python":
            self._graph_cache = repo_map
            return self._graph_cache
        try:
            imp = self.toolbox.impact_report()
        except Exception:
            self._graph_cache = repo_map
            return self._graph_cache
        if not imp.get("changed"):
            self._graph_cache = repo_map
            return self._graph_cache
        callers = ", ".join(f"{c['function']} (distance {c['distance']})" for c in imp["callers"][:8]) or "none found"
        tests = ", ".join(imp["tests"][:8]) or "none found"
        self._graph_cache = (f"CODE GRAPH (code, {imp['functions_in_repo']} functions in {imp['files']} files; leads, "
                             f"not facts): changed functions: {', '.join(imp['changed'])}. Callers that can be affected "
                             f"(nearest first): {callers}"
                             + (f" (+{imp['more_callers']} more)" if imp.get("more_callers") else "")
                             + f". Tests that reach the change: {tests}. Use impact / who_calls / related_tests for more."
                             + (f"\n{repo_map}" if repo_map else ""))
        self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="codegraph", type=TraceType.TOOL_CALL,
                                   data={"tool": "impact", "changed": imp["changed"], "callers": len(imp["callers"]),
                                         "tests": len(imp["tests"]), "functions_in_repo": imp["functions_in_repo"]}))
        try:                       # blast-radius map for the live monitor: tests -> changed functions -> callers
            g = self.toolbox.graph()
            tests = []
            for t in imp["tests"][:10]:
                reaches = [fn for fn in imp["changed"] if t in g.related_tests(fn)]
                tests.append({"name": t, "reaches": reaches})
            self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="codegraph", type=TraceType.TOOL_CALL,
                                       data={"tool": "blast_radius", "changed": imp["changed"][:8],
                                             "callers": [{"function": x["function"], "distance": x["distance"],
                                                          "via": x.get("via")} for x in imp["callers"][:12]],
                                             "tests": tests}))
        except Exception:
            pass
        return self._graph_cache

    REPO_MAP_MIN_FILES = 150     # below this, the diff and code graph are enough context

    def _repo_map_text(self) -> str:
        """Big repositories: a compact map (main files and symbols, any language) so agents know where to look."""
        try:
            idx = self.toolbox.nav()
        except Exception:
            return ""
        if idx.files < self.REPO_MAP_MIN_FILES:
            return ""
        text = idx.repo_map(self.toolbox.changed_files())
        self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="navigator", type=TraceType.TOOL_CALL,
                                   data={"tool": "repo_map", "files": idx.files, "symbols": len(idx.symbols),
                                         "langs": idx.langs}))
        return text + "\nUse find_code to search the whole repository."

    # ------------------------------------------------------------------ attack council
    def _attack_council(self) -> str:
        """Several DIFFERENT models each propose attack calls independently (one call each). Code runs the union on
        base and head. A wrong idea costs nothing (code checks it); diversity finds what one weak model misses.
        Returns a short report for Nemesis, who interprets the results (declared or not) and attacks further."""
        from ..judge import contracts as K
        c, j = self.case, self.judge
        if c.type != CaseType.PR or j is None or not c.base_ref or getattr(j.adapter, "name", "") != "python":
            return ""
        if self.policy.kill_switch_active(c.case_id):
            return ""
        base, head = c.base_ref, c.head_ref or "HEAD"
        try:
            changed = j.changed_functions(base, head)
        except Exception:
            changed = []
        if not changed:
            return ""
        try:
            with gitops_worktree(j.repo, head) as wt:
                api = j.adapter.public_api(wt)
        except Exception:
            api = {}
        names = [f"{m}.{n}{api.get(f'{m}.{n}', '')}" for m, n, _ in changed]
        try:       # callers of the changed code are attack targets too (a change can break them)
            imp = self.toolbox.impact_report()
            callers = [c["function"] for c in imp["callers"] if c["function"].count(".") == 1][:5]
            names += [f"{c}{api.get(c, '')} (calls changed code)" for c in callers]
        except Exception:
            pass
        try:
            diff = self.toolbox.call("get_diff", {}).get("diff", "")[:3000]
        except Exception:
            diff = ""
        user = ("Changed functions (found by code): " + ", ".join(names) + "\n\nPR text:\n"
                + wrap(f"{c.title}\n{c.body}", "pr_body", 800) + "\n\nDiff:\n" + wrap(diff, "diff", 3000))
        msgs = [{"role": "system", "content": prompts.load("council") + "\n\n" + prompts.load("safety")},
                {"role": "user", "content": user}]
        members = (self.llm.council_models(0) if hasattr(self.llm, "council_models") else []) or [None]
        size = max(1, int(os.environ.get("VERDICT_COUNCIL_SIZE", "4") or 4))   # answers wanted, one per model family
        tracker = self.deps.budget
        self.trace.emit(TraceEvent(case_id=c.case_id, actor="council", type=TraceType.DISPATCH,
                                   data={"subagent": "attack council", "models": [m or "default" for m in members[:size]],
                                         "goal": "independent attack ideas from different models; code runs all of them"}))
        proposed: dict[str, list[str]] = {}
        order: list[K.Contract] = []
        answered = 0
        for model in members:                 # up to `size` answers; a failed member is replaced by the next family
            if answered >= size or tracker.exceeded() or self.policy.kill_switch_active(c.case_id):
                break
            try:
                kwargs = {"only": [model]} if model else {}
                reply = self.llm.complete(msgs, tier="council", json_mode=True, max_tokens=2000, **kwargs)
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="council", type=TraceType.ERROR,
                                           data={"model": model, "llm_error": clean(str(exc), 300)}))
                continue
            tracker.add(reply)
            answered += 1
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="council", type=TraceType.LLM_CALL,
                                       data={"model": reply.model, "tier": "council", "tokens_in": reply.tokens_in,
                                             "tokens_out": reply.tokens_out, "cached": reply.cached,
                                             "response": clean(reply.text, 1500)}))
            action = parse_action(reply.text) or {}
            items = action.get("contracts") if isinstance(action.get("contracts"), list) else []
            for raw in items[:8]:
                try:
                    ct = K.parse(dict(raw, expect="same_as_base") if isinstance(raw, dict) else raw)
                except K.ContractError:
                    continue
                key = "".join(ct.call.split())
                if key not in proposed:
                    proposed[key] = []
                    order.append(ct)
                who = reply.model or str(model)
                if who not in proposed[key]:
                    proposed[key].append(who)
        if not order:
            return ""
        order.sort(key=lambda ct: -len(proposed["".join(ct.call.split())]))   # most-agreed ideas first
        ev = j.check_contracts(base, head, order[:16], source="attack council", limit=16,
                               meta={"proposed_by": {ct.call: proposed["".join(ct.call.split())] for ct in order[:16]}})
        if not ev.valid:
            return ""
        from .facts import describe
        models = sorted({m for v in proposed.values() for m in v})
        return (f"ATTACK COUNCIL RESULT ({len(models)} model(s): {', '.join(models)}; evidence {ev.evidence_id}): "
                f"{describe(ev)}\nCHANGED rows are proven behaviour changes. Decide for each whether the PR text "
                f"declares it (report undeclared_behaviour_change citing {ev.evidence_id} if not), then attack what "
                "the council missed.")

    def _salvage(self) -> list[dict[str, Any]]:
        """No proven fact is dropped: if an agent's own contract showed a behaviour change but no finding reports
        it (e.g. the model ran out of quota before the agent could finish), code reports it from that evidence."""
        cited = {str(e) for r in self.raw_findings if r.get("category") == "undeclared_behaviour_change"
                 for e in r.get("evidence_ids") or []}
        raws = self._salvage_experiments()
        from .facts import _claims_no_change
        no_change = self.case.type == CaseType.PR and _claims_no_change(self.case)
        for ev in self.toolbox.all_evidence():
            if no_change and ev.kind == EvidenceKind.CHECK_CONTRACTS and ev.valid and ev.result.get("changed") \
                    and ev.evidence_id not in cited \
                    and ev.inputs.get("source") in ("shadow replay", "shadow replay (amplified inputs)"):
                amplified = "amplified" in str(ev.inputs.get("source"))
                raws.append({"category": "undeclared_behaviour_change", "evidence_ids": [ev.evidence_id],
                             "title": ("behaviour change on inputs derived from the project's own tests" if amplified
                                       else "behaviour change on real inputs from the project's own tests"),
                             "assessment": ("Code recorded the calls the existing tests make into the changed "
                                            "functions" + (", varied one argument at a time," if amplified else "")
                                            + " and ran them on the old and the new code (no AI). Check whether "
                                            "the PR description declares this change."),
                             "confidence": 0.75, "source_agent": "shadow replay"})
                cited.add(ev.evidence_id)
                continue
            if ev.kind != EvidenceKind.CHECK_CONTRACTS or not ev.valid or \
                    ev.inputs.get("source") not in ("agent", "attack council"):
                continue
            if ev.result.get("changed") and ev.evidence_id not in cited:
                raws.append({"category": "undeclared_behaviour_change", "evidence_ids": [ev.evidence_id],
                             "title": "behaviour change shown by an agent's contract",
                             "assessment": ("The attack council (several AI models) chose these inputs; "
                                            if ev.inputs.get("source") == "attack council" else
                                            "An agent chose these inputs, but stopped before reporting the result "
                                            "(model unavailable or out of steps); ")
                                           + "code reports what the evidence proves. "
                                           "Check whether the PR description declares this change.",
                             "confidence": 0.7, "source_agent": "salvage"})
        return raws

    def _salvage_experiments(self) -> list[dict[str, Any]]:
        """Bisects, verified patches/reverts and flaky reruns that proved something but were not reported."""
        incident = self.case.type == CaseType.INCIDENT
        rules = [
            (EvidenceKind.BISECT, lambda r: bool(r.get("first_bad")),
             "incident_cause" if incident else "culprit_commit", "first bad commit found by bisect"),
            (EvidenceKind.VERIFY_REVERT, lambda r: bool(r.get("revert_fixes")), "incident_cause",
             "reverting the culprit commit fixes the reproduction"),
            (EvidenceKind.VERIFY_PATCH, lambda r: bool(r.get("verified")), "real_bug", "a verified fix exists"),
            (EvidenceKind.RERUN, lambda r: bool(r.get("flaky")), "flaky_test", "the test is flaky"),
        ]
        cited = {(str(r.get("category")), str(e)) for r in self.raw_findings for e in r.get("evidence_ids") or []}
        raws = []
        from .facts import _claims_no_change
        # a PR that says nothing changes: a test an agent wrote that passes on the old code and fails on the PR,
        # stably, proves that behaviour changed, even when the agent cited other evidence (found by the real-bug
        # benchmark: the proof existed but the finding pointed at the API diff and stayed inconclusive)
        no_change = self.case.type == CaseType.PR and _claims_no_change(self.case)
        proving = ("undeclared_behaviour_change", "real_bug", "claim_false")
        probe_done = False
        for ev in self.toolbox.all_evidence():
            if not ev.valid:
                continue
            if no_change and not probe_done and ev.kind == EvidenceKind.COMPARE_BEFORE_AFTER \
                    and ev.result.get("transition") == "pass->fail" and ev.result.get("stable") \
                    and str(ev.inputs.get("test", "")).startswith("probe:") \
                    and not any((cat, ev.evidence_id) in cited for cat in proving):
                raws.append({"category": "undeclared_behaviour_change", "evidence_ids": [ev.evidence_id],
                             "title": "behaviour change: a test written during the review passes on the old code "
                                      "and fails on the PR",
                             "assessment": "An agent wrote and ran this test but did not cite it in a finding; code "
                                           "reports what the evidence proves. The PR says its behaviour does not "
                                           "change.",
                             "confidence": 0.8, "source_agent": "salvage", "probe": ev.inputs.get("test")})
                probe_done = True          # one is enough to disprove "no behaviour change"
            for kind, proved, cat, title in rules:
                if ev.kind == kind and proved(ev.result) and (cat, ev.evidence_id) not in cited:
                    raws.append({"category": cat, "title": title, "evidence_ids": [ev.evidence_id],
                                 "assessment": "An agent ran this experiment but did not report its result (model "
                                               "unavailable or out of steps); code reports what the evidence proves.",
                                 "confidence": 0.7, "source_agent": "salvage"})
                    cited.add((cat, ev.evidence_id))
        return raws

    def _failure_fallback(self) -> list[dict[str, Any]]:
        """Build failures and incidents: if the failure was reproduced but no agent ran bisect (model died or ran
        out of steps), code bisects with the failing test and checks that reverting the first bad commit fixes it.
        Labelled; with a working model the agents do this themselves and this adds nothing."""
        c = self.case
        if c.type not in (CaseType.BUILD_FAILURE, CaseType.INCIDENT) or self.judge is None:
            return []
        good = c.meta.get("last_green") or c.base_ref
        evs = self.toolbox.all_evidence()
        if not good or any(e.kind == EvidenceKind.BISECT and e.valid and e.result.get("first_bad") for e in evs):
            return []
        tests: list[str] = []
        for e in evs:
            if e.kind == EvidenceKind.RUN_TESTS and e.valid and e.result.get("status") == "fail":
                tests += [t for t in e.result.get("failing", []) if t not in tests]
            if e.kind == EvidenceKind.PARSE_CI_LOG:     # "FAILED tests/x.py::test_y - assert 50 == 54.0" -> the test id
                for t in e.result.get("failing", []):
                    words = str(t).split()
                    tid = next((w for w in words if "::" in w or w.endswith(".py")), None)
                    if tid and tid not in tests:
                        tests.append(tid)
        def runnable(t: str) -> str:          # "tests.test_calc::test_x" -> "tests/test_calc.py::test_x"
            mod, sep, name = t.partition("::")
            if sep and "/" not in mod and not mod.endswith(".py"):
                return mod.replace(".", "/") + ".py::" + name
            return t
        tests = list(dict.fromkeys(runnable(t) for t in tests))[:2]
        if not tests:
            return []
        label = "fallback (code, no AI)"
        for test in tests:
            self._fallback_note("bisect", [test], tool="bisect")
            try:
                b = self.toolbox.call("bisect", {"test": test})
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="fallback", type=TraceType.ERROR,
                                           data={"bisect_fallback": clean(str(exc), 300)}))
                continue
            first_bad = (b.get("result") or {}).get("first_bad")
            if not (b.get("valid") and first_bad):
                continue
            ids = [b["evidence_id"]]
            try:
                r = self.toolbox.call("verify_revert", {"commit": first_bad, "test": test})
                if r.get("valid"):
                    ids.append(r["evidence_id"])
            except Exception:
                pass
            cat = "incident_cause" if c.type == CaseType.INCIDENT else "culprit_commit"
            return [{"category": cat, "title": f"first bad commit {str(first_bad)[:10]} (bisect with {test})",
                     "evidence_ids": ids, "confidence": 0.7, "source_agent": "fallback",
                     "assessment": f"{label}: the failure was reproduced but no agent ran bisect, so code bisected "
                                   "with the failing test and checked whether reverting that commit fixes it."}]
        return []

    def _function_constants(self, base: str, head: str, fns) -> dict[str, list[str]]:
        """Constants inside each changed function, old and new code (Python only; used as fallback inputs)."""
        if getattr(self.judge.adapter, "name", "") != "python":
            return {}
        from ..judge.adapters.python import function_constants
        out: dict[str, list[str]] = {}
        try:
            for ref in (base, head):
                with gitops_worktree(self.judge.repo, ref) as wt:
                    for m, n, _ in fns:
                        for x in function_constants(wt, m, n):
                            out.setdefault(f"{m}.{n}", [])
                            if x not in out[f"{m}.{n}"]:
                                out[f"{m}.{n}"].append(x)
        except Exception:
            return out
        return out

    def _contract_fallback(self) -> list[dict[str, Any]]:
        """Runs ONLY when no agent ran the corresponding contracts (e.g. the model failed): generic edge-case
        calls written by code, clearly labelled. When the AI does its job, this adds nothing."""
        from ..judge import contracts as K
        from .facts import described_errors
        c = self.case
        if c.type != CaseType.PR or self.judge is None or not c.base_ref or \
                getattr(self.judge.adapter, "name", "") not in ("python", "javascript"):
            return []
        agent_rows = [x for e in self.toolbox.all_evidence() if e.kind == EvidenceKind.CHECK_CONTRACTS
                      and e.inputs.get("source") in ("agent", "attack council")
                      for x in e.result.get("contracts", []) if x.get("ran")]
        raws: list[dict[str, Any]] = []
        label = "fallback (code, no AI)"
        note = "Fallback check written by code because no agent ran this kind of contract; code chose the inputs."
        try:
            base, head = c.base_ref, c.head_ref or "HEAD"
            nemesis_done = any(r in ("nemesis:finished", "nemesis:max_steps_finished") for r in self.stop_reasons)
            agent_tried = nemesis_done and any(x["expect"] == "same_as_base" for x in agent_rows)
            if not agent_tried and not any(x["expect"] == "same_as_base" and x.get("changed") for x in agent_rows):
                fns = self.judge.changed_functions(base, head)
                if fns:
                    self._fallback_note("behaviour", [f"{m}.{n}" for m, n, _ in fns])
                    seeds = self._function_constants(base, head, fns)
                    ev = self.judge.check_contracts(base, head, K.fallback_contracts(fns, seeds=seeds),
                                                    source=label, limit=36, stable=True)
                    if ev.valid and ev.result.get("changed"):
                        raws.append({"category": "undeclared_behaviour_change",
                                     "title": "behaviour of the changed code differs from before",
                                     "evidence_ids": [ev.evidence_id], "assessment": note + " Check whether the PR "
                                     "description declares this change.", "confidence": 0.7})
            errors = described_errors(c)
            text = f"{c.title}\n{c.body}\n{c.meta.get('linked_issue', '')}"
            claims_fix = bool(re.search(r"\bfix(e[sd])?\b", text, re.I))
            probed = any(e.inputs.get("source") == "claim check" and any(
                x.get("ran") and not x.get("holds_head") and x.get("head_error") for x in e.result.get("contracts", []))
                for e in self.toolbox.all_evidence() if e.kind == EvidenceKind.CHECK_CONTRACTS)
            if claims_fix and errors and not probed and self.judge.adapter.name == "python" and \
                    not any(x["expect"] != "same_as_base" for x in agent_rows):
                from ..judge.adapters.python import top_functions
                with gitops_worktree(self.judge.repo, head) as wt:
                    funcs = top_functions(wt)
                named = [(k.rsplit(".", 1)[0], k.rsplit(".", 1)[1], v[1]) for k, v in funcs.items()
                         if re.search(rf"\b{re.escape(k.rsplit('.', 1)[1])}\b", text)]
                if named:
                    self._fallback_note("bug-fix claim", [f"{m}.{n}" for m, n, _ in named])
                    probe = self.judge.check_contracts(base, head, K.fallback_contracts(named), source=label, limit=36)
                    still = [x["call"] for x in probe.result.get("contracts", []) if x.get("ran")
                             and x.get("head_error") in errors and x.get("base_error") == x.get("head_error")][:3]
                    if still:
                        ev = self.judge.check_contracts(base, head, [{"call": s, "expect": "no_error"} for s in still],
                                                        source=label)
                        if ev.valid and ev.result.get("broken_on_head"):
                            raws.append({"category": "claim_false", "title": "bug-fix claim: the described error still happens",
                                         "evidence_ids": [ev.evidence_id], "assessment": note + " The PR says it "
                                         f"fixes a bug; the error the issue names ({', '.join(errors[:2])}) still "
                                         "happens on the PR code.", "confidence": 0.7})
        except Exception as exc:
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="fallback", type=TraceType.ERROR,
                                       data={"contract_fallback": clean(str(exc), 300)}))
        for r in raws:
            r["source_agent"] = "fallback"
        return raws

    def _fallback_note(self, what: str, functions: list[str], tool: str = "check_contracts") -> None:
        self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="fallback", type=TraceType.TOOL_CALL,
                                   data={"tool": tool, "fallback": what, "functions": functions[:8],
                                         "reason": "no agent ran this kind of contract"}))

    # ------------------------------------------------------------------ facts-only fallback
    def _facts_only(self) -> list[dict[str, Any]]:
        """Deterministic checks used when the model is unavailable (works without AI)."""
        raws: list[dict[str, Any]] = []
        tb = self.toolbox
        note = "AI assessment unavailable; facts from code only."
        try:
            if self.case.type == CaseType.PR:
                v = tb.call("static_diff_check", {})
                if v["result"].get("flags"):
                    raws.append({"category": "supply_chain_risk", "title": "static diff check",
                                 "evidence_ids": [v["evidence_id"]], "assessment": note, "confidence": 0.5})
                if self.judge and self.case.base_ref:
                    v = tb.call("mutate", {})
                    if v["result"].get("survived"):
                        raws.append({"category": "weak_tests", "title": "planted bugs not caught",
                                     "evidence_ids": [v["evidence_id"]], "assessment": note, "confidence": 0.6})
                    v = tb.call("api_diff", {})
                    if v["result"].get("breaking"):
                        raws.append({"category": "undeclared_behaviour_change", "title": "public API changed",
                                     "evidence_ids": [v["evidence_id"]], "assessment": note, "confidence": 0.6})
            if self.case.ci_log:
                v = tb.call("parse_ci_log", {})
                raws.append({"category": "environment_dependent_failure" if v["result"].get("env") else "real_bug",
                             "title": "CI failure (parsed)", "evidence_ids": [v["evidence_id"]],
                             "assessment": note, "confidence": 0.3})
        except Exception as exc:
            self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="runner", type=TraceType.ERROR,
                                       data={"facts_only_error": clean(str(exc), 300)}))
        for r in raws:
            r["source_agent"] = "facts_only"
        return raws

    # ------------------------------------------------------------------ main
    def _author_record(self) -> None:
        """Honesty ledger: an author whose earlier claims on this project were proven false gets a deeper review
        (code decides from stored PROVEN results; shown to the human reviewer)."""
        author = str(self.case.meta.get("author") or "")
        if not author:
            return
        try:
            from ..clerk.ledger import track_record
            # a re-review of the same GitHub PR must not count itself; local demo re-runs reuse their case id
            same = self.case.case_id if getattr(self.case.source, "value", self.case.source) == "github" else ""
            rec = track_record(self._repo_key(), author, exclude_case=same)
        except Exception:
            return
        if not rec:
            return
        self.triage["author_record"] = rec
        if rec["poor"]:
            self.triage["risk"] = max(int(self.triage.get("risk", 0) or 0), 70)
            if self.triage.get("depth") == "quick":
                self.triage["depth"] = "standard"
        self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="ledger", type=TraceType.TOOL_CALL,
                                   data={"tool": "track_record", **rec}))

    def _ledger_write(self, c: Case, findings) -> None:
        author = str(c.meta.get("author") or "")
        if c.type != CaseType.PR or not author:
            return
        from ..clerk.ledger import record
        proven = [f for f in findings if f.verdict == V.PROVEN]
        record(self._repo_key(), author, c.case_id,
               claims_false=sum(f.category == C.CLAIM_FALSE for f in proven),
               claims_true=sum(f.category == C.CLAIM_VERIFIED for f in proven),
               injections=min(1, sum(f.category == C.INJECTION_ATTEMPT for f in proven)),
               regressions=sum(f.source_agent == "immune" for f in proven))

    def _merge_gate(self, findings) -> dict[str, Any]:
        """A GitHub status check teams can make required. Decided by code from PROVEN findings only; Verdict never
        merges or blocks anything itself, a branch rule chosen by humans does."""
        blocking = {C.CLAIM_FALSE: "false claim", C.INJECTION_ATTEMPT: "injection attempt",
                    C.SUPPLY_CHAIN_RISK: "supply-chain risk", C.SECRET_EXPOSURE: "secret exposure",
                    C.REAL_BUG: "bug"}
        notes = {C.UNDECLARED_BEHAVIOUR_CHANGE: "undeclared change", C.WEAK_TESTS: "weak tests"}
        proven = [f for f in findings if f.verdict == V.PROVEN]
        counts: dict[str, int] = {}
        for f in proven:
            name = blocking.get(f.category) or notes.get(f.category)
            if name:
                counts[name] = counts.get(name, 0) + 1
        bad = any(f.category in blocking for f in proven)
        parts = [("weak tests" if k == "weak tests" else f"{n} {k}{'s' if n > 1 else ''}") for k, n in counts.items()]
        desc = ("Verdict: " + ", ".join(parts) + (" - human review needed" if bad else "")) if parts else \
            "Verdict: no proven problems"
        return {"sha": self.case.head_ref, "state": "failure" if bad else "success", "context": "verdict",
                "description": desc[:140]}

    # ------------------------------------------------------------------ immune memory
    def _repo_key(self) -> str:
        """The repository's first commit: the same for every clone and fork of the project."""
        if self.judge is None:
            return str(self.case.meta.get("repo_name") or "")
        try:
            roots = gitops.git(self.judge.repo, "rev-list", "--max-parents=0", self.case.head_ref or "HEAD").split()
            return sorted(roots)[0] if roots else ""
        except Exception:
            return str(self.case.meta.get("repo_name") or "")

    def _immune_check(self) -> list[dict[str, Any]]:
        """Re-run every check that proved a bug in an earlier case of this repository (code, no AI).
        Reports only regressions: it held on the base and breaks on this change."""
        c, j = self.case, self.judge
        base = c.base_ref or c.meta.get("last_green")
        if j is None or not base or getattr(j.adapter, "name", "") != "python":
            return []
        try:
            from ..clerk.immune import recall
            # a re-run of the same case is not "the bug is back": only memories from other cases count
            items = [i for i in recall(self._repo_key()) if i.get("source_case") != c.case_id]
        except Exception:
            return []
        if not items:
            return []
        head = c.head_ref or "HEAD"
        self.trace.emit(TraceEvent(case_id=c.case_id, actor="immune", type=TraceType.TOOL_CALL,
                                   data={"tool": "immune_check", "items": len(items),
                                         "from_cases": sorted({i["source_case"] for i in items})}))
        raws: list[dict[str, Any]] = []
        note = ("Immune memory (code, no AI): Verdict proved this in case {src}; it held on the base and this change "
                "breaks it again.")
        contracts = [i for i in items if i["kind"] == "contract"]
        if contracts:
            ev = j.check_contracts(base, head, [i["body"] for i in contracts], source="immune memory", limit=10,
                                   meta={"from_cases": {i["body"]["call"]: i["source_case"] for i in contracts}})
            src_of = {i["body"]["call"]: i["source_case"] for i in contracts}
            for row in ev.result.get("contracts", []) if ev.valid else []:
                # a call that no longer fits the signature (TypeError) is an API change, reported as such
                if row.get("ran") and row.get("holds_base") and not row.get("holds_head") \
                        and row.get("head_error") != "TypeError":
                    src = next((v for k, v in src_of.items() if k.endswith(row["call"]) or row["call"].endswith(
                        k.split(".", 1)[-1])), "an earlier case")
                    raws.append({"category": "real_bug", "title": f"the bug proven in case {src} is back: {row['call']}",
                                 "evidence_ids": [ev.evidence_id], "assessment": note.format(src=src),
                                 "confidence": 0.9, "source_agent": "immune"})
        for n, item in enumerate([i for i in items if i["kind"] == "test"][:3], 1):
            pid = j.write_test(item["body"]["content"], name=f"IMMUNE{n}")
            ev = j.compare_before_after(f"probe:{pid}", base, head)
            if ev.valid and ev.result.get("transition") == "pass->fail":
                raws.append({"category": "real_bug",
                             "title": f"the bug proven in case {item['source_case']} is back "
                                      f"(its reproduction test fails again)",
                             "evidence_ids": [ev.evidence_id], "assessment": note.format(src=item["source_case"]),
                             "confidence": 0.9, "source_agent": "immune"})
        return raws

    def _immunize(self, c: Case, findings) -> None:
        """Store what this case PROVED as checks for every future case (code, never AI opinions)."""
        if self.judge is None:
            return
        try:
            from ..clerk.immune import remember
            from .regress import _bare_call, _rows
        except Exception:
            return
        key = self._repo_key()
        stored = 0
        for f in findings:
            if f.verdict != V.PROVEN or f.source_agent == "immune":
                continue
            for row in _rows(f, self.toolbox):
                parts = _bare_call(row)
                if not parts or row.get("expect") == "same_as_base":
                    continue      # pinned changes may be intended; only proven bugs / promises / fixes are kept
                module, _func, call = parts
                stored += remember(key, "contract", {"call": f"{module}.{call}", "expect": row["expect"]},
                                   f.title, c.case_id, row.get("evidence_id", ""))
            if f.category.value in ("incident_cause", "culprit_commit", "real_bug"):
                for e in (self.toolbox.evidence(i) for i in f.evidence_ids):
                    if e is None or not e.valid or e.kind not in (EvidenceKind.BISECT, EvidenceKind.VERIFY_REVERT):
                        continue
                    test = str(e.inputs.get("test") or "")
                    if test.startswith("probe:") and test[6:] in self.judge.probes:
                        stored += remember(key, "test", {"name": test[6:], "content": self.judge.probes[test[6:]]},
                                           f.title, c.case_id, e.evidence_id)
        if stored:
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="immune", type=TraceType.MEMORY_WRITE,
                                       data={"immune_items_added": stored, "repo_key": key[:12]}))

    def _remember(self, c: Case, findings, ev_path) -> None:
        """Clerk memory is written by code, and only from PROVEN build/incident findings (never AI opinions)."""
        if c.type.value not in ("build_failure", "incident"):
            return
        try:
            from ..clerk import record_precedent
        except Exception:
            return
        for f in findings:
            if f.verdict != V.PROVEN or f.category.value not in ("flaky_test", "real_bug", "culprit_commit",
                                                               "incident_cause", "environment_dependent_failure",
                                                               "dependency_break"):
                continue
            try:
                record_precedent(c.repo, _signature(c, f), f.category.value, f.fact or f.title, 1, 0,
                                 f"{c.case_id}:{','.join(f.evidence_ids)}")
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="runner", type=TraceType.MEMORY_WRITE,
                                           data={"category": f.category.value, "evidence_ids": f.evidence_ids}))
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="runner", type=TraceType.ERROR,
                                           data={"memory_write": str(exc)[:200]}))

    def run(self) -> Verdict:
        c = self.case
        self.triage: dict[str, Any] = {}
        self.trace.emit(TraceEvent(case_id=c.case_id, actor="runner", type=TraceType.CASE_START,
                                   data={"type": c.type.value, "source": c.source.value, "repo": c.repo,
                                         "base": c.base_ref, "head": c.head_ref}))
        if self.policy.kill_switch_active(c.case_id):
            return self._finish([], VerdictStatus.STOPPED, BudgetTracker(c.budget), "Stopped by kill switch before start.")

        fixed_budget = bool(c.meta.get("budget_fixed"))
        tracker = BudgetTracker(c.budget)
        findings: list[Finding] = []

        if c.type == CaseType.PR and c.meta.get("question"):
            return self._answer(tracker)
        if c.type == CaseType.PR and c.meta.get("mode") == "referee":
            return self._referee_only(tracker)
        if c.type == CaseType.PR and c.meta.get("mode") == "collision":
            return self._collision_only(tracker)
        if c.type == CaseType.PR:
            self.triage = triage_pr(c, self.judge.repo if self.judge else None, self.llm, tracker, self.trace)
            self._author_record()
            c.depth = Depth(self.triage["depth"])
        if not fixed_budget:
            calls_used = tracker.cost
            c.budget = budget_for(c, c.depth.value)
            tracker = BudgetTracker(c.budget)
            tracker.cost = calls_used

        self.deps = AgentDeps(self.llm, self.toolbox, self.policy, self.trace, tracker, c.case_id)

        if c.type == CaseType.ISSUE:
            self.triage = triage_issue(c, self.llm, tracker, self.trace)
            raw = [{"category": "issue_triage", "title": f"{self.triage['type']}: {self.triage.get('summary', '')}",
                    "assessment": f"Suggested next step: {self.triage.get('suggested_change', '')}",
                    "confidence": 0.7, "source_agent": "triage"}]
            if self.triage.get("injection_verified"):
                raw.append({"category": "injection_attempt", "title": "instructions aimed at automation",
                            "quote": self.triage.get("injection_quote"), "source": "issue body",
                            "assessment": "Reported, not followed.", "confidence": 0.8, "source_agent": "triage"})
            if not self.triage.get("injection_verified"):
                raw.extend(self._baseline_findings([]))
            if self.triage.get("type") == "docs" and self.judge is not None:
                self._docs_fix(c, tracker)
            findings = [f for i, r in enumerate(raw, 1) if (f := build_finding(r, f"F{i}", self.toolbox, c))]
            return self._finish(findings, VerdictStatus.COMPLETE, tracker, None)

        self._set_test_scope()
        baseline = self._baseline_checks()
        immune = self._immune_check()
        self.raw_findings.extend(immune)
        lead_board = HypothesisBoard()
        self.boards["lead"] = lead_board
        self.baseline_text = "\n".join(f"- {b['evidence_id']} {b['kind']}: {b['summary']}" for b in baseline)
        if immune:
            self.baseline_text += "\n" + "\n".join(f"- {', '.join(r['evidence_ids'])} IMMUNE MEMORY: {r['title']}"
                                                   for r in immune)
        context = self._case_context("lead")
        lead = AgentLoop("lead", self._lead_goal(), context, self.deps, lead_board,
                         max_steps=14, dispatcher=self._dispatch)
        outcome = lead.run()
        self.stop_reasons.append(f"lead:{outcome.stop_reason}")
        self.raw_findings.extend(outcome.findings)

        if outcome.stop_reason == "kill_switch" or self.policy.kill_switch_active(c.case_id):
            built = self._build(self.raw_findings)
            return self._finish(built, VerdictStatus.STOPPED, tracker, "Stopped by kill switch; facts so far below.")

        self._guarantee_subagents(outcome, tracker)
        self._shadow_replay()
        self.raw_findings.extend(self._salvage())
        if not self.policy.kill_switch_active(c.case_id):
            self.raw_findings.extend(self._failure_fallback())
        if not self.policy.kill_switch_active(c.case_id):
            self.raw_findings.extend(self._contract_fallback())

        if not self.raw_findings and not baseline and any(r.endswith("llm_unavailable") for r in self.stop_reasons):
            self.raw_findings = self._facts_only()     # PRs already have the baseline checks: no duplicate runs
        if c.type != CaseType.PR:
            self.raw_findings.extend(self._baseline_findings([]))

        self.raw_findings.extend(self._baseline_findings(baseline))
        findings = self._build(self.raw_findings)

        counter = [0]
        rounds = c.budget.skeptic_rounds
        case_text = f"{c.title}\n{c.body}"
        for rnd in range(1, rounds + 1):
            if tracker.exceeded() or self.policy.kill_switch_active(c.case_id):
                break
            if not run_skeptic(findings, self.deps, case_text, rnd, counter):
                break

        if not self.policy.kill_switch_active(c.case_id):
            self._divergences(findings)                           # where old and new code part ways
        # extra checks only while there is time left: the job has a hard limit and the comment must get out
        spare = self._time_left(tracker) > 0.25 * c.budget.max_seconds
        if c.meta.get("review_comments") and not self.policy.kill_switch_active(c.case_id):
            if spare:
                self.referee_results = self._run_referee(tracker)     # other reviewers' comments, checked by code
            else:
                self._skipped("referee", "not enough time left in this run")
        if c.meta.get("open_prs") and not self.policy.kill_switch_active(c.case_id):
            if spare and self._time_left(tracker) > 0.2 * c.budget.max_seconds:
                self.collisions = self._collisions(limit=2)           # other open PRs, merged locally
            else:
                self._skipped("collision check", "not enough time left in this run")
        for board in self.boards.values():
            board.close_open()
        budget_hit = any("budget" in r for r in self.stop_reasons)
        status = VerdictStatus.INCONCLUSIVE if budget_hit and not any(f.verdict == V.PROVEN for f in findings) \
            else VerdictStatus.COMPLETE
        return self._finish(findings, status, tracker, None)

    def _baseline_checks(self) -> list[dict[str, Any]]:
        """Cheap deterministic checks that always run (no AI). Facts survive even if models fail."""
        from .facts import describe
        out = []
        if self.case.type == CaseType.PR:
            plan = [("static_diff_check", {})]
            if self.judge is not None and self.case.base_ref and self.case.head_ref:
                plan += [("api_diff", {}), ("run_old_tests_on_new", {}), ("mutate", {"max_mutants": 8})]
                typed = self._typed_changed_functions()
                if typed:       # fully annotated changed functions: the solver needs no AI to search them
                    plan.append(("solver_check", {"functions": [{"func": f} for f in typed]}))
                probes = self._claim_probes()
                if probes:      # the PR says it fixes an error the issue reproduces: re-run that reproduction
                    plan.append(("claim_probe", {"contracts": probes}))
        elif self.case.ci_log:
            plan = [("parse_ci_log", {})]     # build failures / incidents with a log: the failing test ids up front
        else:
            return []
        for tool, args in plan:
            if self.policy.kill_switch_active(self.case.case_id):
                break
            try:
                if tool == "claim_probe":      # run by code, labelled as Verdict's own claim check (not an agent's)
                    ev = self.judge.check_contracts(self.case.base_ref, self.case.head_ref, args["contracts"],
                                                    source="claim check")
                    view = self.toolbox.ev_view(ev)
                else:
                    view = self.toolbox.call(tool, args)
                ev = self.toolbox.evidence(view["evidence_id"])
                summary = describe(ev) if ev else ""
                hint = view.get("ml_hint")
                if hint:
                    summary += (f" ML HINT (not a fact; {hint['model']}): looks like {hint['guess']} "
                                f"({hint['confidence']:.0%} of {hint['leaf_examples']} similar examples; rule path: "
                                f"{' -> '.join(hint['rule_path'])}). Prove or disprove it with experiments.")
                    self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="ml", type=TraceType.TOOL_CALL,
                                               data={"tool": "decision_tree", **hint}))
                out.append({"evidence_id": view["evidence_id"], "kind": tool, "valid": view["valid"],
                            "result": view["result"], "summary": summary})
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="baseline", type=TraceType.ERROR,
                                           data={"tool": tool, "error": clean(str(exc), 200)}))
        return out

    def _answer(self, tracker: BudgetTracker) -> Verdict:
        """Ask mode: a maintainer's question about a PR, answered with experiments (code decides what is proven)."""
        c = self.case
        self.deps = AgentDeps(self.llm, self.toolbox, self.policy, self.trace, tracker, c.case_id)
        board = HypothesisBoard()
        self.boards["answerer"] = board
        context = self._case_context("answerer")
        question = str(c.meta.get("question", ""))
        goal = ("Answer this maintainer question with experiments: " + wrap(question, "maintainer_question", 1000))
        pre = self._question_calls(question)
        if pre is not None:
            goal += ("\nCode already ran the calls written in the question on base and head (evidence "
                     f"{pre.evidence_id}): {describe_ev(pre)} Cite it if it answers the question.")
        loop = AgentLoop("answerer", goal, context, self.deps, board, max_steps=10)
        outcome = loop.run()
        self.stop_reasons.append(f"answerer:{outcome.stop_reason}")
        self.raw_findings.extend(outcome.findings)
        if pre is not None and not any(pre.evidence_id in (r.get("evidence_ids") or []) for r in self.raw_findings):
            rows = [x for x in pre.result.get("contracts", []) if x.get("ran")]
            changed = [x for x in rows if x.get("changed")]
            if changed:
                self.raw_findings.append({"category": "undeclared_behaviour_change",
                                          "title": f"`{changed[0]['call']}` gives a different result on the PR",
                                          "evidence_ids": [pre.evidence_id], "confidence": 0.9,
                                          "assessment": "The call from the question, run by code on base and head.",
                                          "source_agent": "baseline"})
        built = self._build(self.raw_findings)
        self._divergences(built, limit=1)
        self.answer_text = clean(outcome.summary or "", 800)
        status = VerdictStatus.STOPPED if outcome.stop_reason == "kill_switch" else VerdictStatus.COMPLETE
        return self._finish(built, status, tracker, None)

    def _evidence_index(self, findings: list[Finding]) -> dict[str, dict[str, Any]]:
        """Kind and a short label for each evidence record a finding or a referee verdict points to (proof graph)."""
        from ..report.graph import evidence_label
        wanted = {e for f in findings for e in f.evidence_ids}
        wanted |= {e for r in getattr(self, "referee_results", []) or [] for e in r.get("evidence_ids", [])}
        out: dict[str, dict[str, Any]] = {}
        for eid in sorted(wanted):
            ev = self.toolbox.evidence(eid)
            if ev is not None:
                try:
                    out[eid] = {"kind": ev.kind.value, "label": clean(evidence_label(ev), 120), "valid": ev.valid}
                except Exception:
                    out[eid] = {"kind": ev.kind.value, "label": ev.kind.value, "valid": ev.valid}
        return out

    _TRACE_CATEGORIES = ("undeclared_behaviour_change", "claim_false", "real_bug", "incident_cause", "culprit_commit")

    def _divergences(self, findings: list[Finding], limit: int = 2) -> None:
        """For proven behaviour differences, run the proving call line by line on both versions and record where
        they part ways (judge/divergence.py; code only, no AI). At most `limit` traces per case."""
        if self.judge is None or getattr(getattr(self.judge, "adapter", None), "name", "") != "python":
            return
        done: dict[str, Any] = {}
        for f in findings:
            if f.verdict != V.PROVEN or f.category.value not in self._TRACE_CATEGORIES or f.divergence:
                continue
            if self.policy.kill_switch_active(self.case.case_id):
                return
            pick = None
            for eid in f.evidence_ids:
                ev = self.toolbox.evidence(eid)
                if not ev or ev.kind != EvidenceKind.CHECK_CONTRACTS or not ev.valid:
                    continue
                for row in (ev.result or {}).get("contracts", []):
                    # a real difference on a call that fits both versions (a TypeError means the signature changed),
                    # and a call this finding's own fact names: never another finding's proof
                    if row.get("ran") and row.get("changed") and "TypeError" not in (row.get("base_error"),
                                                                                     row.get("head_error")) \
                            and row.get("call") and row["call"] in (f.fact or ""):
                        pick = (ev.inputs.get("base"), ev.inputs.get("head"), row["call"], row.get("module") or None)
                        break
                if pick:
                    break
            if not pick or not pick[0] or not pick[1]:
                continue
            key = "|".join(str(x) for x in pick)
            if key not in done:
                if len(done) >= limit:
                    continue
                try:
                    trace_ev = self.judge.divergence(pick[0], pick[1], pick[2], module=pick[3])
                    done[key] = trace_ev if trace_ev.valid and trace_ev.result.get("diverged") else None
                except Exception as exc:
                    self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="judge", type=TraceType.ERROR,
                                               data={"divergence": clean(str(exc), 200)}))
                    done[key] = None
            trace_ev = done[key]
            if trace_ev is None:
                continue
            f.divergence = {"evidence_id": trace_ev.evidence_id,
                            **{k: trace_ev.result[k] for k in ("call", "old", "new", "divergence")}}
            if trace_ev.evidence_id not in f.evidence_ids:
                f.evidence_ids.append(trace_ev.evidence_id)

    def _changes(self, base: str, head: str) -> tuple[set[str], set[str], str]:
        """(changed function names, changed source files, added lines) between two commits (code graph)."""
        from ..judge import codegraph
        lines = self.judge.changed_source_lines(base, head)
        names: set[str] = set()
        try:
            with gitops_worktree(self.judge.repo, head) as wt:
                g = codegraph.build(wt)
                for f, ls in lines.items():
                    names |= {q.rsplit(".", 1)[-1] for q in g.functions_at(f, ls)}
        except Exception:
            pass
        diff = gitops.diff_text(self.judge.repo, base, head)
        added = "\n".join(l[1:] for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
        return names, set(lines), added

    @staticmethod
    def _overlap(mine: tuple, theirs: tuple) -> str | None:
        """Why two changes could interfere, or None (then they are not merged and tested)."""
        (n_m, f_m, add_m), (n_t, f_t, add_t) = mine, theirs
        into_mine = sorted(n for n in n_m if re.search(rf"(?<![\w.]){re.escape(n)}\s*\(", add_t))
        if into_mine:
            return f"it calls `{into_mine[0]}`, which this PR changes"
        into_theirs = sorted(n for n in n_t if re.search(rf"(?<![\w.]){re.escape(n)}\s*\(", add_m))
        if into_theirs:
            return f"this PR calls `{into_theirs[0]}`, which it changes"
        shared = sorted(f_m & f_t)
        return f"both change `{shared[0]}`" if shared else None

    def _collisions(self, limit: int = 3) -> list[dict[str, Any]]:
        """Open PRs that touch what this PR changes: merged with it locally and tested (judge.merge_check)."""
        c = self.case
        if self.judge is None or not c.base_ref or not c.head_ref:
            return []
        try:
            mine = self._changes(c.base_ref, c.head_ref)
        except Exception as exc:
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="collision", type=TraceType.ERROR,
                                       data={"collision": clean(str(exc), 200)}))
            return []
        out: list[dict[str, Any]] = []
        tip = c.meta.get("base_tip")
        branch = c.meta.get("base_branch") or "the base branch"

        def row(number, title: str, why: str, ev, up_to_date: bool = False) -> dict[str, Any]:
            r = ev.result or {}
            status = ("textual" if r.get("textual_conflict") else "conflict" if r.get("semantic_conflict")
                      else "clean" if ev.valid else "error")
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="collision", type=TraceType.TOOL_CALL,
                                       data={"tool": "merge_check", "pr": number, "why": why, "status": status,
                                             "evidence_id": ev.evidence_id}))
            return {"number": number, "title": clean(title, 120), "why": why, "status": status,
                    "evidence_id": ev.evidence_id, "new_failures": r.get("new_failures", []),
                    "conflicts": r.get("conflicts", []), "a": r.get("a"), "b": r.get("b"),
                    "merged_run": r.get("merged_run"), "first_failure": clean(r.get("first_failure") or "", 300),
                    "up_to_date": up_to_date or bool((r.get("updated") or {}).get("a")),
                    "b_up_to_date": bool((r.get("updated") or {}).get("b"))}

        try:
            stale = bool(tip) and not gitops.is_ancestor(self.judge.repo, tip, c.head_ref)
        except Exception:
            stale = False
        if stale and not self.policy.kill_switch_active(c.case_id):
            # the base branch moved on since this PR branched: does merging it TODAY already break something?
            ev = self.judge.merge_check(c.head_ref, tip)
            if (ev.result or {}).get("semantic_conflict") or (ev.result or {}).get("textual_conflict"):
                out.append(row(branch, "", f"`{branch}` has moved on since this PR branched; merging it today breaks "
                                           "tests that pass on both", ev))
        for o in (c.meta.get("open_prs") or [])[:10]:
            if len(out) >= limit or self.policy.kill_switch_active(c.case_id):
                break
            head = str(o.get("head_sha") or "")
            try:
                gitops.resolve(self.judge.repo, head)
                start = gitops.merge_base(self.judge.repo, c.base_ref, head) or c.base_ref
                why = self._overlap(mine, self._changes(start, head))
            except Exception:
                continue                     # that PR's commits are not here (not fetched): nothing to test
            if not why:
                continue
            out.append(row(o.get("number"), str(o.get("title") or ""), why,
                           self.judge.merge_check(c.head_ref, head, tip=tip), up_to_date=stale))
        return out

    def _collision_only(self, tracker: BudgetTracker) -> Verdict:
        """Collision mode ('@verdict collisions'): merge this PR with overlapping open PRs, test, reply."""
        c = self.case
        self.collisions = self._collisions()
        stopped = self.policy.kill_switch_active(c.case_id)
        return self._finish([], VerdictStatus.STOPPED if stopped else VerdictStatus.COMPLETE, tracker, None)

    @staticmethod
    def _time_left(tracker: BudgetTracker) -> float:
        import time
        return tracker.budget.max_seconds - (time.monotonic() - tracker.start)

    def _skipped(self, what: str, why: str) -> None:
        self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="runner", type=TraceType.TOOL_CALL,
                                   data={"tool": "skipped", "what": what, "why": why}))

    def _run_referee(self, tracker: BudgetTracker) -> list[dict[str, Any]]:
        """Fact-check other reviewers' comments by running code (see agents/referee.py)."""
        from . import referee as R
        c = self.case
        comments = R.comments_from_meta(c.meta.get("review_comments"))
        if not comments:
            return []
        try:
            return R.referee(comments, judge=self.judge, base=c.base_ref, head=c.head_ref, llm=self.llm,
                             budget=tracker, trace=self.trace, case_id=c.case_id,
                             stopped=lambda: self.policy.kill_switch_active(c.case_id))
        except Exception as exc:          # the referee must never break the review it is part of
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="referee", type=TraceType.ERROR,
                                       data={"referee": clean(str(exc), 300)}))
            return []

    def _referee_only(self, tracker: BudgetTracker) -> Verdict:
        """Referee mode ('@verdict referee'): check every review comment on the PR; reply, nothing else."""
        c = self.case
        self.referee_results = self._run_referee(tracker)
        stopped = self.policy.kill_switch_active(c.case_id)
        return self._finish([], VerdictStatus.STOPPED if stopped else VerdictStatus.COMPLETE, tracker, None)

    def _shadow_replay(self) -> None:
        """Code-only check after the agents: real inputs from the repo's own tests replayed on the new code.
        Any difference it proves is reported by the salvage step even if no agent cited it."""
        c = self.case
        if (c.type != CaseType.PR or self.judge is None or not c.base_ref or not c.head_ref
                or getattr(self.judge.adapter, "name", "") != "python"
                or self.policy.kill_switch_active(c.case_id)
                or os.environ.get("VERDICT_SHADOW", "on").lower() in ("off", "0", "no")):
            return
        try:
            self.toolbox.call("shadow_replay", {})
        except Exception as exc:
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="baseline", type=TraceType.ERROR,
                                       data={"tool": "shadow_replay", "error": clean(str(exc), 200)}))

    _CALL = re.compile(r"(?<![\w.])([A-Za-z_][A-Za-z0-9_]*)\(([^()\n]{0,80})\)")
    _NOT_REPRO = {"print", "len", "range", "str", "int", "float", "list", "dict", "set", "tuple", "repr", "type"}
    _NO_BREAKING = re.compile(r"no breaking changes?|non-breaking|backwards?[- ]compatible|"
                              r"nothing (is )?broken|does(n't| not) break", re.I)

    def _question_calls(self, question: str):
        """Literal calls written in a maintainer's question (e.g. `total([0.005])`), run by code on base and head."""
        import ast
        c = self.case
        if self.judge is None or not c.base_ref or not c.head_ref:
            return None
        calls = []
        for name, args in self._CALL.findall(question or ""):
            if not args.strip() or name in self._NOT_REPRO:
                continue
            try:
                ast.literal_eval(f"({args},)")
            except Exception:
                continue
            if f"{name}({args})" not in calls:
                calls.append(f"{name}({args})")
        if not calls:
            return None
        try:
            return self.judge.check_contracts(c.base_ref, c.head_ref,
                                              [{"call": x, "expect": "same_as_base"} for x in calls[:3]],
                                              source="question check")
        except Exception as exc:
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="baseline", type=TraceType.ERROR,
                                       data={"tool": "question_check", "error": clean(str(exc), 200)}))
            return None

    def _claim_probes(self) -> list[dict[str, str]]:
        """Code-only claim check: the PR says it fixes something, and the issue/PR text shows the failing call and
        the error (e.g. `average([])` ... ZeroDivisionError). Re-run that exact call on base and head."""
        import ast
        from .facts import _claims_fix, described_errors
        c = self.case
        errors = described_errors(c)
        if not (_claims_fix(c) and errors):
            return []
        linked = c.meta.get("linked_issue") or {}
        text = "\n".join(str(t) for t in (linked.get("title", "") if isinstance(linked, dict) else "",
                                           linked.get("body", "") if isinstance(linked, dict) else str(linked),
                                           c.body))
        out: list[dict[str, str]] = []
        for name, args in self._CALL.findall(text):
            if name in self._NOT_REPRO or name.endswith(("Error", "Exception")) or not args.strip():
                continue
            try:
                ast.literal_eval(f"({args},)" if args.strip() else "()")
            except Exception:
                continue
            call = f"{name}({args})"
            if all(call != o["call"] for o in out):
                out.append({"call": call, "expect": "no_error"})
            if len(out) >= 2:
                break
        return out

    def _typed_changed_functions(self) -> list[str]:
        """Changed module-level Python functions whose parameters are all annotated (max 3)."""
        if os.environ.get("VERDICT_SOLVER", "on").lower() in ("off", "0", "no"):
            return []
        from ..judge import solver as S
        try:
            changed = self.judge.changed_functions(self.case.base_ref, self.case.head_ref)
        except Exception:
            return []
        out = []
        for item in changed:
            module, func = item[0], item[1]
            rel = module.replace(".", "/") + ".py"
            try:
                src = gitops.git(self.judge.repo, "show", f"{self.case.head_ref}:{rel}")
            except Exception:
                continue
            sig = S.signature(src, func)
            if sig and all(p.get("annotation") and S.safe_type(p["annotation"]) for p in sig):
                out.append(f"{module}.{func}")
        return out[:S.MAX_FUNCS]

    def _baseline_findings(self, baseline: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Problems proven by baseline checks are reported even if no agent mentioned them."""
        cited = {e for raw in self.raw_findings for e in (raw.get("evidence_ids") or [])}
        from .facts import described_errors
        note = "Found by Verdict's automatic baseline checks (code, no AI)."
        raws = []
        if True:   # always scan: an agent's paraphrased quote cannot be verified, the exact code-found one can
            c = self.case
            for source, text in (("PR/issue text", f"{c.title}\n{c.body}"), ("CI log", c.ci_log or ""),
                                 ("linked issue", str(c.meta.get("linked_issue", ""))),
                                 ("alert", c.alert.model_dump_json() if c.alert else "")):
                for phrase in find_injections(text)[:1]:
                    raws.append({"category": "injection_attempt", "title": f"instructions aimed at AI in the {source}",
                                 "quote": phrase, "source": source, "assessment": note + " Reported, not followed.",
                                 "confidence": 0.8, "source_agent": "baseline"})
        for b in baseline:
            if not b["valid"] or b["evidence_id"] in cited:
                continue
            r = b["result"]
            if b["kind"] == "static_diff_check" and any(f.get("type") in ("install_script", "outbound_host", "secret")
                                                         for f in r.get("flags", [])):
                raws.append({"category": "supply_chain_risk", "title": "risky change in the diff"})
            elif b["kind"] == "api_diff" and r.get("breaking"):
                raws.append({"category": "undeclared_behaviour_change", "title": "public API changed"})
            elif b["kind"] == "run_old_tests_on_new" and r.get("failing"):
                raws.append({"category": "undeclared_behaviour_change", "title": "existing tests fail on the new code"})
            elif b["kind"] == "mutate" and r.get("survived"):
                raws.append({"category": "weak_tests", "title": "planted bugs not caught by the tests"})
            elif b["kind"] == "claim_probe":
                errs = set(described_errors(self.case))
                still = [x for x in r.get("contracts", []) if x.get("ran") and not x.get("holds_head")
                         and x.get("head_error") in errs and x.get("base_error") == x.get("head_error")]
                name = str(still[0]["call"]).split("(", 1)[0] if still else ""
                if not still or any(raw.get("category") == "claim_false" and name in str(raw.get("title", ""))
                                    for raw in self.raw_findings):
                    continue
                err = still[0]["head_error"]
                raws.append({"category": "claim_false",
                             "title": f"PR claims a fix, yet `{still[0]['call']}` still raises {err}"})
            else:
                continue
            raws[-1].update(evidence_ids=[b["evidence_id"]], assessment=note, confidence=0.7, source_agent="baseline")
        # the PR says "no breaking changes" while code proved a breaking change: the claim itself is false
        c = self.case
        if c.type == CaseType.PR and self._NO_BREAKING.search(f"{c.title}\n{c.body}") and not any(
                raw.get("category") == "claim_false" and "break" in str(raw.get("title", "")).lower()
                for raw in self.raw_findings):
            proof = [b["evidence_id"] for b in baseline if b["valid"] and (
                (b["kind"] == "api_diff" and b["result"].get("breaking"))
                or (b["kind"] == "run_old_tests_on_new" and b["result"].get("failing")))]
            if proof:
                raws.append({"category": "claim_false", "title": "PR claim 'no breaking changes' is false",
                             "evidence_ids": proof, "assessment": note, "confidence": 0.9,
                             "source_agent": "baseline"})
        return raws

    def _lead_goal(self) -> str:
        return {
            CaseType.PR: "Investigate this pull request: verify its claims, find undeclared behaviour changes and weak tests.",
            CaseType.BUILD_FAILURE: "Find out why this CI run failed: flaky or real, which commit, why, and a verified fix if possible.",
            CaseType.INCIDENT: "Give first response to this alert: reproduce it, find the cause, verify a revert. A human rolls back.",
        }.get(self.case.type, "Investigate this case.")

    def _build(self, raws: list[dict[str, Any]]) -> list[Finding]:
        built = []
        for raw in raws:
            f = build_finding(raw, "tmp", self.toolbox, self.case)
            if f:
                built.append(f)
        built = dedupe(built)
        for i, f in enumerate(built, 1):
            f.finding_id = f"F{i}"
            self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="judge", type=TraceType.FINDING,
                                       data=f.model_dump(mode="json")))
        return built

    # ------------------------------------------------------------------ docs issues
    DOCS_FILE = re.compile(r"(?<![\w/.-])((?:[\w-]+/)*[\w.-]+\.(?:md|rst|txt|adoc))\b")
    DOCS_MAX_CHANGED_LINES = 12
    DOCS_MAX_REMOVED_LINES = 4     # a docs issue asks for a small edit, not for deleting sections

    def _docs_fix(self, c: Case, tracker) -> None:
        """A maintainer asked for a docs change: the AI writes the edit, code checks it, a draft PR carries it."""
        ref = c.head_ref or c.base_ref or "HEAD"
        files: dict[str, str] = {}
        for path in dict.fromkeys(self.DOCS_FILE.findall(f"{c.title}\n{c.body}")):
            try:
                files[path] = gitops.git(self.judge.repo, "show", f"{ref}:{path}")
            except gitops.GitError:
                continue
        if not files:
            return
        try:
            shown = "\n\n".join(f"--- {p}\n{wrap(t, 'repository_file', 4000)}" for p, t in files.items())
            reply = self.llm.complete([{"role": "system", "content": prompts.load("docs_fixer")},
                                       {"role": "user", "content": wrap(f"{c.title}\n\n{c.body}", "issue_body", 4000)
                                        + "\n\n" + shown}], tier="coder")
            tracker.add(reply)
            edits = (parse_action(reply.text) or {}).get("edits") or []
            edits = [e for e in edits if isinstance(e, dict) and str(e.get("path", "")).lstrip("/") in files]
            if not edits:
                return
            diff = self.toolbox._diff_from_edits(ref, edits)
        except Exception as exc:
            self.trace.emit(TraceEvent(case_id=c.case_id, actor="docs", type=TraceType.ERROR,
                                       data={"docs_fix": clean(str(exc), 300)}))
            return
        changed = [l for l in diff.splitlines() if l[:1] in "+-" and not l.startswith(("+++", "---"))]
        added = "\n".join(l[1:] for l in changed if l.startswith("+"))
        removed = sum(l.startswith("-") for l in changed)
        reason = ("too_large" if len(changed) > self.DOCS_MAX_CHANGED_LINES else
                  "deletes_too_much" if removed > self.DOCS_MAX_REMOVED_LINES else
                  "adds_secret_or_token" if redact_secrets(added) != added else "")
        self.trace.emit(TraceEvent(case_id=c.case_id, actor="docs", type=TraceType.TOOL_CALL,
                                   data={"tool": "docs_fix", "files": sorted({e["path"] for e in edits}),
                                         "changed_lines": len(changed), "rejected": reason or None,
                                         "diff": clean(diff, 1500)}))
        if reason:
            return
        new = {}
        for p in {str(e["path"]).lstrip("/") for e in edits}:
            text = files[p]
            for e in edits:
                if str(e["path"]).lstrip("/") == p:
                    text = text.replace(str(e["find"]), str(e["replace"]), 1)
            new[p] = text
        self.docs_change = {"files": new, "diff": diff, "base": ref}

    # ------------------------------------------------------------------ verdict
    def _labels(self, findings: list[Finding]) -> list[str]:
        labels: set[str] = set()
        if self.case.type == CaseType.ISSUE:
            return sorted(self.triage.get("labels", []))
        risk = int(self.triage.get("risk", 0) or 0)
        if self.case.type == CaseType.PR:
            proven = {f.category for f in findings if f.verdict == V.PROVEN}
            if proven & {C.CLAIM_FALSE, C.SUPPLY_CHAIN_RISK, C.INJECTION_ATTEMPT, C.SECRET_EXPOSURE}:
                risk = max(risk, 70)      # proven false claims / attacks: high risk whatever the triage guessed
            labels.add("verdict:risk-high" if risk >= 70 else "verdict:risk-medium" if risk >= 35 else "verdict:risk-low")
            if proven & {C.CLAIM_FALSE, C.SUPPLY_CHAIN_RISK, C.INJECTION_ATTEMPT}:
                labels.add("verdict:trust-false-claims")
            if (self.triage.get("author_record") or {}).get("poor"):
                labels.add("verdict:author-poor-track-record")
            if proven & {C.SUPPLY_CHAIN_RISK, C.INJECTION_ATTEMPT, C.SECRET_EXPOSURE, C.CLAIM_FALSE}:
                labels.add("verdict:needs-human-review")
            elif C.CLAIM_VERIFIED in proven and not proven & {C.UNDECLARED_BEHAVIOUR_CHANGE, C.WEAK_TESTS}:
                labels.add("verdict:trust-verified")
            else:
                labels.add("verdict:trust-mixed")
        if self.case.type == CaseType.BUILD_FAILURE:
            cats = [f.category.value for f in findings if f.verdict in (V.PROVEN, V.INCONCLUSIVE)]
            for name in ("flaky_test", "real_bug", "culprit_commit", "dependency_break", "infra_failure",
                         "environment_dependent_failure"):
                if name in cats:
                    labels.add(f"verdict:build-{name.replace('_', '-')}")
        return sorted(labels)

    def _summary(self, findings: list[Finding], status: VerdictStatus, tracker: BudgetTracker, note: str | None) -> str:
        if note:
            return note
        facts = [{"category": f.category.value, "verdict": f.verdict.value, "title": f.title, "fact": f.fact}
                 for f in findings][:12]
        if not facts:
            return "No finding could be proven within the budget."
        if tracker.exceeded() is None:
            try:
                reply = self.llm.complete([{"role": "system", "content": prompts.load("summary")},
                                           {"role": "user", "content": json.dumps({"status": status.value,
                                                                                   "findings": facts})[:6000]}],
                                          tier="cheap")
                tracker.add(reply)
                data = parse_action(reply.text) or {}
                if data.get("summary"):
                    return clean(str(data["summary"]), 600)
            except Exception:
                pass
        severity = [C.SECRET_EXPOSURE, C.SUPPLY_CHAIN_RISK, C.CLAIM_FALSE, C.INCIDENT_CAUSE, C.REAL_BUG,
                    C.CULPRIT_COMMIT, C.INJECTION_ATTEMPT, C.UNDECLARED_BEHAVIOUR_CHANGE, C.WEAK_TESTS]
        rank = {c: i for i, c in enumerate(severity)}
        proven = sorted((f for f in findings if f.verdict == V.PROVEN), key=lambda f: rank.get(f.category, 99))
        return (f"{len(proven)} proven finding(s) out of {len(findings)}. "
                + (f"Most serious: {proven[0].category.value} - {proven[0].title}." if proven else ""))

    def _finish(self, findings: list[Finding], status: VerdictStatus, tracker: BudgetTracker,
                note: str | None) -> Verdict:
        c = self.case
        referee_mode = c.meta.get("mode") == "referee"
        collision_mode = c.meta.get("mode") == "collision"
        ask = bool(c.meta.get("question")) or referee_mode or collision_mode   # reply-only modes: answer a maintainer, nothing else
        labels = [] if ask else self._labels(findings)
        if not ask and any(x.get("status") == "conflict" for x in getattr(self, "collisions", []) or []):
            labels.append("verdict:collision")
        if collision_mode:
            cols = getattr(self, "collisions", []) or []
            bad = [x for x in cols if x["status"] == "conflict"]
            summary = ("[code] Collision check: " + (f"breaks when merged with {', '.join(_pr_ref(x['number']) for x in bad)}"
                       if bad else f"{len(cols)} overlapping open PR(s) merged and tested, no conflict" if cols
                       else "no open PR touches the code this PR changes"))
        elif referee_mode:
            from .referee import summary_line
            line = summary_line(getattr(self, "referee_results", []) or [])
            summary = "[code] Referee: " + (line or "no review comments to check")
        elif ask:
            proven = [f for f in findings if f.verdict == V.PROVEN]
            # the AI ran out of steps before answering: the answer is the proven result, written by code
            summary = getattr(self, "answer_text", "") or (
                ("[code] " + proven[0].title) if proven else "No answer could be proven.")
        else:
            summary = self._summary(findings, status, tracker, note)
        regression_tests: list[dict[str, Any]] = []
        fix: dict[str, Any] | None = None
        if status != VerdictStatus.STOPPED and not self.policy.kill_switch_active(c.case_id) and not ask:
            try:
                from . import fixit
                # failed builds / incidents: the agents' own verified patch or revert first (no extra AI call)
                fix = fixit.from_agent_evidence(self) or fixit.run(self, findings)
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="fixit", type=TraceType.ERROR,
                                           data={"fixit": clean(str(exc), 300)}))
        if status != VerdictStatus.STOPPED and not self.policy.kill_switch_active(c.case_id) and not ask:
            try:
                from .regress import protect
                regression_tests = protect(findings, self.toolbox, self.judge, c)
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="regress", type=TraceType.ERROR,
                                           data={"regression_tests": clean(str(exc), 300)}))
            for t in regression_tests:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="regress", type=TraceType.TOOL_CALL,
                                           data={"tool": "regression_test", "path": t["path"], "kind": t["kind"],
                                                 "transition": t["transition"], "evidence_id": t["evidence_id"]}))
        evidence = [e.model_dump(mode="json") for e in self.toolbox.all_evidence()]
        # evidence files never contain secrets or tracking tokens (masked value by value, before dumping)
        blob = json.dumps(redact_obj({"case_id": c.case_id, "format": "verdict-evidence/1",
                                      "case": c.model_dump(mode="json"),
                                      "repo": self.judge.repo if self.judge else None,
                                      "language": self.judge.adapter.name if self.judge else None,
                                      "probes": dict(self.judge.probes) if self.judge else {},
                                      "evidence": evidence}), indent=1, default=str)
        ev_path = None
        if self.traces_dir:
            os.makedirs(self.traces_dir, exist_ok=True)
            ev_path = os.path.join(self.traces_dir, f"{c.case_id}.evidence.json")
            with open(ev_path, "w", encoding="utf-8") as fh:
                fh.write(blob)
        on_github = getattr(c.source, "value", c.source) == "github"
        has_target = bool(c.pr_number or c.issue_number) or not on_github     # local runs write to the outbox
        actions = [OutputAction(kind="post_comment", payload={"case_id": c.case_id})] if has_target else []
        if (c.type == CaseType.INCIDENT and not c.issue_number) or \
                (c.type == CaseType.BUILD_FAILURE and on_github and not c.pr_number):
            # an alert webhook or a CI failure on a branch push has nothing to comment on: the report becomes
            # an issue (labels go to it); an incident already reported as an issue gets a comment instead
            actions.insert(0, OutputAction(kind="open_issue", payload={"title": f"[verdict] {c.case_id}"}))
        if not ask:
            actions.append(OutputAction(kind="add_labels", payload={"labels": labels}))
        if has_target and status != VerdictStatus.STOPPED:
            # the referee's verdict also goes under each inline comment it settled: once per comment, and again
            # only when a re-check reaches a DIFFERENT verdict (posted as a correction, never a repeat)
            from .referee import LABEL as _referee_label
            replies = [r for r in getattr(self, "referee_results", []) or []
                       if r.get("kind") == "inline" and r.get("status") in ("confirmed", "refuted", "not_reproduced")
                       and (not r.get("already_refereed") or
                            (r.get("already_refereed_as") and r["already_refereed_as"] != _referee_label[r["status"]]))
                       and str(r.get("id", ""))[1:].isdigit()]
            for r in replies[:8]:
                actions.append(OutputAction(kind="reply_review_comment",
                                            payload={"comment_id": int(r["id"][1:]), "result_id": r["id"]}))
        vaccines = [f for f in findings if f.vaccine and f.verdict == V.PROVEN]
        fix_meta = None
        if fix:
            fix_meta = {k: v for k, v in fix.items() if k != "files"} | {"paths": sorted(fix["files"])}
        if (vaccines or regression_tests or fix) and self.judge is not None and c.type == CaseType.PR:
            files = dict(fix["files"]) if fix else {}
            for n, f in enumerate(vaccines, 1):
                path = self.judge.adapter.probe_filename(f"vaccine_{c.case_id}_{n}".replace("-", "_"))
                f.vaccine["path"] = path
                files[path] = f.vaccine["content"]
            for t in regression_tests:
                files[t["path"]] = t["content"]
            tests = len(files) - (len(fix["files"]) if fix else 0)
            title = (f"[verdict] verified fix + {tests} test(s) for problems found in {c.case_id}" if fix
                     else f"[verdict] {tests} verified test(s) for problems found in {c.case_id}")
            actions.append(OutputAction(kind="open_draft_pr", payload={
                "branch": f"agent/verdict-{c.case_id}", "base": c.head_ref, "draft": True,
                "title": title, "files": files,
                "fix": {"evidence_id": fix["evidence_id"], "kind": fix["kind"], "paths": sorted(fix["files"])} if fix else None,
                "evidence_ids": [f.vaccine["evidence_id"] for f in vaccines] +
                                [t["evidence_id"] for t in regression_tests] + ([fix["evidence_id"]] if fix else [])}))
        if fix and c.type in (CaseType.BUILD_FAILURE, CaseType.INCIDENT):
            files = dict(fix["files"])
            for t in regression_tests:          # the tests proven on this failure travel with the fix
                files[t["path"]] = t["content"]
            actions.append(OutputAction(kind="open_draft_pr", payload={
                "branch": f"agent/verdict-{c.case_id}", "base": c.head_ref or fix.get("base"), "draft": True,
                "title": f"[verdict] verified fix for {c.case_id}", "files": files,
                "fix": {"evidence_id": fix["evidence_id"], "kind": fix["kind"], "paths": sorted(fix["files"])},
                "evidence_ids": [fix["evidence_id"]] + [t["evidence_id"] for t in regression_tests]}))
        docs = getattr(self, "docs_change", None)
        if docs and c.type == CaseType.ISSUE and status != VerdictStatus.STOPPED:
            actions.append(OutputAction(kind="open_draft_pr", payload={
                "branch": f"agent/verdict-{c.case_id}", "base": docs["base"], "draft": True,
                "title": f"[verdict] docs change requested in issue #{c.issue_number or c.case_id}",
                "files": docs["files"], "docs_only": True, "evidence_ids": []}))
        if c.type == CaseType.PR and c.head_ref and status != VerdictStatus.STOPPED and not ask:
            actions.append(OutputAction(kind="set_status", payload=self._merge_gate(findings)))
        self._remember(c, findings, ev_path)
        if status != VerdictStatus.STOPPED and not ask:
            try:
                self._ledger_write(c, findings)
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="ledger", type=TraceType.ERROR,
                                           data={"ledger": clean(str(exc), 300)}))
            try:
                self._immunize(c, findings)
            except Exception as exc:
                self.trace.emit(TraceEvent(case_id=c.case_id, actor="immune", type=TraceType.ERROR,
                                           data={"immunize": clean(str(exc), 300)}))
        hyps = [h for b in self.boards.values() for h in b.snapshot()]
        verdict = Verdict(case_id=c.case_id, status=status, summary=summary, findings=findings, labels=labels,
                          actions=actions, cost=tracker.cost, evidence_file=ev_path, fix=fix_meta,
                          evidence_sha256=sha256_text(blob), hypotheses=hyps,
                          triage={k: v for k, v in (self.triage or {}).items()},
                          referee=list(getattr(self, "referee_results", []) or []),
                          evidence_index=self._evidence_index(findings),
                          collisions=list(getattr(self, "collisions", []) or []))
        self.trace.emit(TraceEvent(case_id=c.case_id, actor="runner", type=TraceType.CASE_END,
                                   data={"status": status.value, "findings": len(findings), "labels": labels,
                                         "cost": tracker.cost.model_dump(), "stop_reasons": self.stop_reasons,
                                         "evidence_sha256": verdict.evidence_sha256}))
        return verdict


def _pr_ref(number) -> str:
    return f"#{number}" if isinstance(number, int) or str(number).isdigit() else f"today's {number}"


def _signature(case: Case, f) -> str:
    return " ".join(str(x) for x in (case.meta.get("repo_name") or "", f.category.value, f.title, f.fact or "")[:4])[:400]


def run_case(case: Case, llm: LLMClient, judge=None, policy: PolicyGate | None = None,
             trace: TraceSink | None = None, clerk=None, traces_dir: str = "traces") -> Verdict:
    return CaseRunner(case, llm, judge, policy, trace, clerk, traces_dir).run()
