"""Triage: code computes the numbers, a cheap model judges depth / sorts issues."""
from __future__ import annotations

import re
from typing import Any

from .. import prompts
from ..interfaces import LLMClient
from ..judge import gitops
from ..models import Case, CaseType, DEFAULT_BUDGETS, Depth, TraceEvent, TraceType
from .budget import BudgetTracker
from .loop import parse_action
from .untrusted import clean, quote_present, wrap

DEPS_FILES = ("package.json", "package-lock.json", "yarn.lock", "pnpm-lock.yaml", "requirements.txt",
              "pyproject.toml", "poetry.lock", "setup.py", "setup.cfg", "go.mod", "Cargo.toml", "Gemfile")
BOT_HINTS = re.compile(r"(\[bot\]|copilot|codex|devin|sweep|claude|cursor|ai-agent|bot$)", re.I)
ORDER = {Depth.QUICK: 0, Depth.STANDARD: 1, Depth.DEEP: 2}


def pr_metrics(case: Case, repo: str | None) -> dict[str, Any]:
    diff = case.meta.get("diff", "")
    files: list[str] = []
    added = removed = 0
    if repo and case.base_ref and case.head_ref:
        for line in gitops.git(repo, "diff", "--numstat", case.base_ref, case.head_ref).splitlines():
            parts = line.split("\t")
            if len(parts) == 3:
                a, r, f = parts
                added += int(a) if a.isdigit() else 0
                removed += int(r) if r.isdigit() else 0
                files.append(f)
        diff = gitops.diff_text(repo, case.base_ref, case.head_ref)
    else:
        files = re.findall(r"^\+\+\+ b/(\S+)", diff, re.M)
        added = sum(1 for l in diff.splitlines() if l.startswith("+") and not l.startswith("+++"))
        removed = sum(1 for l in diff.splitlines() if l.startswith("-") and not l.startswith("---"))
    sensitive = case.meta.get("sensitive_paths", [])
    tests = [f for f in files if re.search(r"(^|/)(tests?|__tests__)/|test_|_test\.|\.test\.|\.spec\.", f)]
    code = [f for f in files if f not in tests and not f.lower().endswith((".md", ".txt", ".rst"))]
    return {
        "files_changed": len(files), "lines_added": added, "lines_removed": removed,
        "code_files": len(code), "test_files_changed": len(tests),
        "docs_only": bool(files) and not code and not tests,
        "dependency_files_changed": [f for f in files if f.split("/")[-1] in DEPS_FILES],
        "install_script_added": bool(re.search(r'^\+.*"(pre|post)?install"\s*:', diff, re.M)),
        "sensitive_paths_touched": [f for f in files if any(f.startswith(s) for s in sensitive)],
        "author_looks_automated": bool(BOT_HINTS.search(str(case.meta.get("author", "")))),
        "logic_without_tests": bool(code) and not tests,
    }


def rule_depth(m: dict[str, Any]) -> tuple[Depth, int]:
    if m["docs_only"]:
        return Depth.QUICK, 10
    risk = 20 + min(30, (m["lines_added"] + m["lines_removed"]) // 10)
    if m["install_script_added"] or m["sensitive_paths_touched"]:
        risk += 40
    if m["dependency_files_changed"]:
        risk += 15
    if m["logic_without_tests"]:
        risk += 10
    risk = min(risk, 100)
    return (Depth.DEEP if risk >= 60 else Depth.STANDARD), risk


def triage_pr(case: Case, repo: str | None, llm: LLMClient, budget: BudgetTracker, trace) -> dict[str, Any]:
    m = pr_metrics(case, repo)
    depth, risk = rule_depth(m)
    result: dict[str, Any] = {"metrics": m, "rule_depth": depth.value, "rule_risk": risk, "llm": None}
    model_note = ""
    try:
        from ..ml import pr_risk
        result["model"] = pr_risk(m)
        model_note = (f"\nML risk hint ({result['model']['model']}): {result['model']['risk']}/100, factors: "
                      f"{', '.join(result['model']['top_factors']) or 'none'}")
    except Exception:
        pass
    try:
        reply = llm.complete([{"role": "system", "content": prompts.load("triage_pr")},
                              {"role": "user", "content": f"Numbers from code: {m}{model_note}\nTitle and body:\n"
                               + wrap(f"{case.title}\n\n{case.body}", "pr_body", 3000)}], tier="cheap")
        budget.add(reply)
        data = parse_action(reply.text) or {}
        llm_depth = Depth(data.get("depth", depth.value)) if data.get("depth") in ("quick", "standard", "deep") else depth
        # The model may raise depth; code never lets text lower it below the rule result.
        if ORDER[llm_depth] > ORDER[depth]:
            depth = llm_depth
        risk = max(risk, int(data.get("risk", 0) or 0))
        result["llm"] = {k: data.get(k) for k in ("depth", "risk", "reason", "suspected_ai_written",
                                                   "injection_suspected")}
    except Exception as exc:  # triage must never block the case
        result["llm_error"] = clean(str(exc), 200)
    if result.get("model"):
        risk = max(risk, int(result["model"]["risk"]))    # a hint may raise risk, never lower it
    result.update(depth=depth.value, risk=min(risk, 100))
    trace.emit(TraceEvent(case_id=case.case_id, actor="triage", type=TraceType.TRIAGE, data=result))
    return result


def triage_issue(case: Case, llm: LLMClient, budget: BudgetTracker, trace) -> dict[str, Any]:
    result: dict[str, Any] = {"type": "other", "summary": "", "suggested_change": "", "labels": []}
    try:
        reply = llm.complete([{"role": "system", "content": prompts.load("triage_issue")},
                              {"role": "user", "content": wrap(f"{case.title}\n\n{case.body}", "issue_body", 6000)}],
                             tier="cheap")
        budget.add(reply)
        data = parse_action(reply.text) or {}
        result.update({k: data.get(k) for k in ("type", "summary", "suggested_change", "labels",
                                                 "injection_attempt", "injection_quote", "notes") if k in data})
    except Exception as exc:
        result["llm_error"] = clean(str(exc), 200)
    result["labels"] = [f"verdict:{str(l).split(':')[-1][:30]}" for l in (result.get("labels") or [])][:4]
    if result.get("type") not in ("incident", "bug", "docs", "question", "other"):
        result["type"] = "other"
    result["labels"].append(f"verdict:issue-{result['type']}")
    result["labels"] = sorted(set(result["labels"]))
    result["injection_verified"] = bool(result.get("injection_attempt")) and quote_present(
        str(result.get("injection_quote") or ""), case.title, case.body)
    trace.emit(TraceEvent(case_id=case.case_id, actor="triage", type=TraceType.TRIAGE,
                          data={k: clean(str(v), 400) if isinstance(v, str) else v for k, v in result.items()}))
    return result


def budget_for(case: Case, depth: str) -> Any:
    if case.type in (CaseType.BUILD_FAILURE, CaseType.INCIDENT):
        return DEFAULT_BUDGETS["failure"]
    return DEFAULT_BUDGETS.get(depth, DEFAULT_BUDGETS["standard"])
