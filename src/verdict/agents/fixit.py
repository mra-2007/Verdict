"""Fix-it: Verdict fixes what it proved. The AI writes the fix; code proves it.

For a PROVEN bug in a pull request (a false "fixed" claim or a real bug) that is backed by contract rows:
  1. code collects the expectations the PR's code must meet (contracts that fail on it today) and the ones it
     already meets (they must keep holding);
  2. the coder model writes the smallest fix as exact find/replace edits to the source files it was shown;
  3. code applies the fix on top of the PR, re-runs every expectation and the test suite, and rejects any edit to
     tests (anti-cheat);
  4. if a check fails, the model gets those facts and tries once more (at most 2 tries).
Only a fix that passes every check is offered, as a draft PR next to the regression tests. Build failures and
incidents reuse the agent's own verified patch or revert (no extra AI call).
"""
from __future__ import annotations

import json
from typing import Any

from .. import prompts
from ..judge import gitops
from ..models import (Case, CaseType, EvidenceKind, Finding, FindingCategory as C, FindingVerdict as V, TraceEvent,
                      TraceType)
from .facts import _claims_fix, described_errors
from .loop import parse_action
from .untrusted import clean, wrap

MAX_TRIES = 2
MAX_MUST = 4
MAX_KEEP = 8
MAX_SOURCE_CHARS = 12000
FIX_CATEGORIES = {C.CLAIM_FALSE, C.REAL_BUG}


def _key(call: str) -> str:
    return "".join(str(call).split())


def targets(findings: list[Finding], toolbox, case: Case) -> tuple[list[dict], list[dict], list[str]]:
    """(must, keep, modules): expectations a fix must make true, ones it must keep true, modules involved."""
    errors = set(described_errors(case))
    claims_fix = _claims_fix(case)
    must: dict[str, dict] = {}
    modules: list[str] = []
    bug_ids = {i for f in findings if f.verdict == V.PROVEN and f.category in FIX_CATEGORIES for i in f.evidence_ids}
    for ev in toolbox.all_evidence():
        if ev.kind != EvidenceKind.CHECK_CONTRACTS or not ev.valid or ev.evidence_id not in bug_ids:
            continue
        for x in ev.result.get("contracts", []):
            if not x.get("ran") or x.get("fuzz"):
                continue
            expect = str(x.get("expect", ""))
            if expect != "same_as_base" and not x.get("holds_head") and not expect.startswith("raises:"):
                want = expect
            elif (expect.startswith("raises:") and x.get("holds_head") and claims_fix
                  and expect.split(":", 1)[1].strip() in errors):
                want = "no_error"          # the PR claims to fix this error, yet it is still raised
            else:
                continue
            must.setdefault(_key(x["call"]), {"call": x["call"], "expect": want, "now": str(x.get("head", ""))})
            if x.get("module") and x["module"] not in modules:
                modules.append(x["module"])
    keep: dict[str, dict] = {}
    for ev in toolbox.all_evidence():       # what already holds on the PR's code must keep holding after the fix
        if ev.kind != EvidenceKind.CHECK_CONTRACTS or not ev.valid:
            continue
        for x in ev.result.get("contracts", []):
            expect = str(x.get("expect", ""))
            k = _key(x.get("call", ""))
            if (x.get("ran") and not x.get("fuzz") and x.get("holds_head") and expect != "same_as_base"
                    and k not in must and not (expect.startswith("raises:") and expect.split(":", 1)[1].strip() in errors)):
                keep.setdefault(k, {"call": x["call"], "expect": expect})
    return list(must.values())[:MAX_MUST], list(keep.values())[:MAX_KEEP], modules


def _sources(judge, ref: str, modules: list[str]) -> dict[str, str]:
    files: dict[str, str] = {}
    total = 0
    for m in modules:
        for path in (m.replace(".", "/") + ".py", m.replace(".", "/") + "/__init__.py"):
            try:
                text = gitops.git(judge.repo, "show", f"{ref}:{path}")
            except gitops.GitError:
                continue
            if total + len(text) > MAX_SOURCE_CHARS:
                break
            files[path] = text
            total += len(text)
            break
    return files


def _expect_text(expect: str) -> str:
    if expect == "no_error":
        return "must not raise"
    if expect.startswith("raises:"):
        return f"must raise {expect.split(':', 1)[1]}"
    if expect.startswith("equals:"):
        return f"must return {expect.split(':', 1)[1]}"
    return expect


def _apply_edits(files: dict[str, str], edits: list[dict]) -> dict[str, str]:
    new = dict(files)
    for e in edits:
        path = str(e["path"]).lstrip("/")
        new[path] = new[path].replace(str(e["find"]), str(e["replace"]), 1)
    return {p: t for p, t in new.items() if t != files.get(p)}


def run(runner, findings: list[Finding]) -> dict[str, Any] | None:
    """Fix-it for a PR case. Returns the verified fix (files + evidence) or None."""
    c, judge, toolbox, trace = runner.case, runner.judge, runner.toolbox, runner.trace
    if judge is None or c.type not in (CaseType.PR, CaseType.BUILD_FAILURE, CaseType.INCIDENT) or not c.head_ref:
        return None
    if getattr(runner.policy, "sandbox_enabled", True) is False:
        return None
    must, keep, modules = targets(findings, toolbox, c)
    if not must:
        return None
    files = _sources(judge, c.head_ref, modules)
    if not files:
        return None
    tracker = runner.deps.budget if getattr(runner, "deps", None) else None
    facts = "\n".join(f"- `{m['call']}` {_expect_text(m['expect'])}; on the PR's code it {m['now'] or 'fails'}"
                      for m in must)
    kept = "\n".join(f"- `{k['call']}` {_expect_text(k['expect'])}" for k in keep) or "- (none recorded)"
    shown = "\n\n".join(f"--- {p}\n{wrap(t, 'repository_file', 6000)}" for p, t in files.items())
    msgs = [{"role": "system", "content": prompts.load("fixer") + "\n\n" + prompts.load("safety")},
            {"role": "user", "content": f"Expectations to make true (proved broken by running the code):\n{facts}\n\n"
                                        f"Expectations that hold now and must keep holding:\n{kept}\n\n"
                                        f"PR text:\n{wrap(c.title + chr(10) + c.body, 'pr_body', 800)}\n\n{shown}"}]
    trace.emit(TraceEvent(case_id=c.case_id, actor="fixit", type=TraceType.DISPATCH,
                          data={"subagent": "fix-it", "goal": "write a fix for the proven bug; code re-runs every check",
                                "must": [m["call"] for m in must], "keep": len(keep)}))
    for attempt in range(1, MAX_TRIES + 1):
        # Fix-it has its own reserve of MAX_TRIES calls on top of the case budget (it runs after the
        # investigation, which may have used the whole budget); the kill switch still stops it.
        over = tracker is not None and tracker.cost.calls >= tracker.budget.max_calls + MAX_TRIES
        if over or runner.policy.kill_switch_active(c.case_id):
            trace.emit(TraceEvent(case_id=c.case_id, actor="fixit", type=TraceType.ERROR,
                                  data={"fixit": "stopped: kill switch" if not over else "stopped: no budget left"}))
            return None
        try:
            reply = runner.llm.complete(msgs, tier="coder", json_mode=True, max_tokens=2500)
        except Exception as exc:
            trace.emit(TraceEvent(case_id=c.case_id, actor="fixit", type=TraceType.ERROR,
                                  data={"llm_error": clean(str(exc), 300)}))
            return None
        if tracker:
            tracker.add(reply)
        trace.emit(TraceEvent(case_id=c.case_id, actor="fixit", type=TraceType.LLM_CALL,
                              data={"model": reply.model, "tier": "coder", "tokens_in": reply.tokens_in,
                                    "tokens_out": reply.tokens_out, "cached": reply.cached,
                                    "response": clean(reply.text, 1500)}))
        data = parse_action(reply.text) or {}
        edits = [e for e in (data.get("edits") or []) if isinstance(e, dict)
                 and str(e.get("path", "")).lstrip("/") in files and e.get("find")]
        if not edits:
            return None
        try:
            diff = toolbox._diff_from_edits(c.head_ref, edits)
            new_files = _apply_edits(files, edits)
        except Exception as exc:
            feedback = f"Your edits could not be applied: {clean(str(exc), 300)}"
            msgs = msgs + [{"role": "assistant", "content": reply.text}, {"role": "user", "content": feedback}]
            continue
        ev = judge.verify_fix(c.head_ref, diff, [{"call": m["call"], "expect": m["expect"]} for m in must],
                              [{"call": k["call"], "expect": k["expect"]} for k in keep])
        r = ev.result
        trace.emit(TraceEvent(case_id=c.case_id, actor="fixit", type=TraceType.TOOL_CALL,
                              data={"tool": "verify_fix", "attempt": attempt, "evidence_id": ev.evidence_id,
                                    "verified": r.get("verified"), "suite": r.get("suite"),
                                    "diff": clean(diff, 1500)}))
        if r.get("verified") and new_files:
            return {"files": new_files, "diff": diff, "evidence_id": ev.evidence_id, "kind": "verify_fix",
                    "why": clean(str(data.get("why") or ""), 300), "attempts": attempt,
                    "must": r.get("must", []), "keep": len(r.get("keep", [])), "suite": r.get("suite"),
                    "suite_scope": r.get("suite_scope")}
        still = [f"`{m['call']}` {_expect_text(m['expect'])} but now {m['now']}" for m in r.get("must", [])
                 if not m.get("holds")]
        broke = [f"`{k['call']}` {_expect_text(k['expect'])} but now {k['now']}" for k in r.get("keep", [])
                 if not k.get("holds")]
        failing = r.get("suite_failing") or []
        feedback = ("Code checked your fix and it is not good enough yet. "
                    + (f"Still broken: {'; '.join(still)}. " if still else "")
                    + (f"Your fix broke: {'; '.join(broke)}. " if broke else "")
                    + (f"Failing tests: {', '.join(failing[:5])}. " if failing else "")
                    + (f"Rejected: {ev.invalid_reason}. " if not ev.valid else "")
                    + "Reply with new edits against the ORIGINAL files (same JSON format).")
        msgs = msgs + [{"role": "assistant", "content": reply.text}, {"role": "user", "content": feedback}]
    return None


def from_agent_evidence(runner) -> dict[str, Any] | None:
    """Build failures / incidents: package the agent's own verified patch or revert (no extra AI call)."""
    c, judge, toolbox = runner.case, runner.judge, runner.toolbox
    if judge is None or c.type not in (CaseType.BUILD_FAILURE, CaseType.INCIDENT):
        return None
    ref = toolbox._ref(None, "head") if hasattr(toolbox, "_ref") else c.head_ref
    for ev in reversed(toolbox.all_evidence()):
        if not ev.valid:
            continue
        if ev.kind == EvidenceKind.VERIFY_PATCH and ev.result.get("verified"):
            files = judge.files_after_patch(ev.inputs.get("ref") or ref, str(ev.inputs.get("patch", "")))
            if files:
                return {"files": files, "diff": str(ev.inputs.get("patch", ""))[:20000], "evidence_id": ev.evidence_id,
                        "kind": "verify_patch", "base": ev.inputs.get("ref") or ref,
                        "why": "the patch the Build Doctor proposed; tests pass with it", "suite": ev.result.get("suite")}
        if ev.kind == EvidenceKind.VERIFY_REVERT and ev.result.get("revert_fixes") and ev.result.get("suite_after") == "pass":
            files = judge.files_after_revert(ev.inputs.get("ref") or ref, str(ev.inputs.get("commit", "")))
            if files:
                commit = str(ev.inputs.get("commit", ""))[:10]
                return {"files": files, "diff": "", "evidence_id": ev.evidence_id, "kind": "verify_revert",
                        "base": ev.inputs.get("ref") or ref,
                        "why": f"revert of {commit}: the failing check passes and the suite passes after it",
                        "suite": ev.result.get("suite_after")}
    return None


def describe(fix: dict[str, Any]) -> str:
    """One paragraph for the comment (facts from evidence only)."""
    if fix["kind"] == "verify_fix":
        made = "; ".join(f"`{m['call']}` now {m['now']}" for m in fix.get("must", []))
        return (f"Verdict wrote a fix and proved it (evidence {fix['evidence_id']}): {made}. "
                f"{fix.get('keep', 0)} expectation(s) that already held still hold; test suite: {fix.get('suite')}. "
                f"Files: {', '.join(sorted(fix['files']))}.")
    return f"{fix['why'].capitalize()} (evidence {fix['evidence_id']}). Files: {', '.join(sorted(fix['files']))}."


def as_json(fix: dict[str, Any]) -> str:
    return json.dumps({k: v for k, v in fix.items() if k != "files"}, default=str)
