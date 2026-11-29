"""`verdict replay <case>`: re-run every experiment from an evidence file, with no AI.

Each piece of evidence is re-executed by the Judge on the same commits (and the same
AI-written test files, which are stored in the evidence file) and its key result is compared
with the recorded one. This is how anyone can check Verdict's facts without trusting it.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any

from .judge import Judge
from .models import Case, EvidenceKind

KEY_FIELDS: dict[str, list[str]] = {
    "run_tests": ["status"],
    "compare_before_after": ["transition", "stable"],
    "rerun": ["flaky"],
    "bisect": ["first_bad"],
    "mutate": ["killed", "survived"],
    "run_old_tests_on_new": ["failing"],
    "verify_patch": ["applied", "verified"],
    "verify_revert": ["revert_fixes"],
    "api_diff": ["breaking", "removed"],
    "verify_vaccine": ["verified"],
    "static_diff_check": ["flags"],
    "parse_ci_log": ["failing", "exit_code"],
    "check_contracts": ["contracts", "broken_on_head", "fixed_by_pr", "changed", "ran"],
    "divergence": ["old", "new", "diverged", "where"],
    "merge_check": ["textual_conflict", "semantic_conflict", "new_failures"],
}


@dataclass
class ReplayResult:
    case_id: str
    rows: list[dict[str, Any]] = field(default_factory=list)

    @property
    def matched(self) -> int:
        return sum(r["outcome"] == "match" for r in self.rows)

    @property
    def mismatched(self) -> int:
        return sum(r["outcome"] == "mismatch" for r in self.rows)

    @property
    def skipped(self) -> int:
        return sum(r["outcome"] == "skipped" for r in self.rows)

    def ok(self) -> bool:
        return bool(self.rows) and self.matched == len(self.rows)


def find_evidence_file(case_or_path: str, traces_dir: str = "traces") -> str:
    if os.path.isfile(case_or_path):
        return case_or_path
    path = os.path.join(traces_dir, f"{case_or_path}.evidence.json")
    if os.path.isfile(path):
        return path
    raise FileNotFoundError(f"no evidence file for '{case_or_path}' (looked for {path})")


def _rerun(judge: Judge | None, kind: str, inputs: dict[str, Any], case: Case) -> dict[str, Any]:
    i = inputs
    if kind == "static_diff_check":
        from .agents.tools import Toolbox
        return Toolbox(case, judge=judge).t_static_diff_check({})["result"]
    if kind == "parse_ci_log":
        from .agents.tools import Toolbox
        return Toolbox(case, judge=judge).t_parse_ci_log({})["result"]
    if judge is None:
        raise RuntimeError("needs the repository (pass --repo)")
    if kind == "check_contracts":
        from .judge import contracts as K

        contracts = []
        for raw in i["contracts"]:
            contract = K.parse(raw)
            if raw.get("module"):
                contract.module = raw["module"]
            contracts.append(contract)

        evidence = judge.check_contracts(
            i["base"],
            i["head"],
            contracts,
            source=i.get("source", "agent"),
            limit=len(contracts),
        )
        if not evidence.valid:
            raise RuntimeError("contract replay did not produce valid evidence")
        return evidence.result
    if kind == "merge_check":
        return judge.merge_check(i["a"], i["b"], tip=i.get("tip")).result
    if kind == "divergence":
        return judge.divergence(i["base"], i["head"], i["call"], module=i.get("module")).result
    if kind == "run_tests":
        return judge.run_tests(i["ref"], i.get("test"), env=i.get("env") or None).result
    if kind == "compare_before_after":
        return judge.compare_before_after(i["test"], i["base"], i["head"], env=i.get("env") or None).result
    if kind == "rerun":
        return judge.rerun(i["test"], i["ref"], int(i.get("n", 5)), env=i.get("env") or None).result
    if kind == "bisect":
        return judge.bisect(i["test"], i["good"], i["bad"]).result
    if kind == "mutate":
        return judge.mutate(i["ref"], files_lines=i.get("files_lines"), test=i.get("test")).result
    if kind == "run_old_tests_on_new":
        return judge.run_old_tests_on_new(i["base"], i["head"]).result
    if kind == "verify_patch":
        if "patch" not in i:
            raise RuntimeError("patch text not stored in this evidence file")
        return judge.verify_patch(i["patch"], i["ref"], i.get("target")).result
    if kind == "verify_revert":
        return judge.verify_revert(i["commit"], i["ref"], i["test"]).result
    if kind == "api_diff":
        return judge.api_diff(i["base"], i["head"]).result
    if kind == "verify_vaccine":
        return judge.check_vaccine(i["test"], i["ref"], i.get("files_lines") or {}).result
    raise RuntimeError(f"replay not supported for {kind}")


def _norm(value: Any) -> Any:
    if isinstance(value, list):
        return sorted(json.dumps(v, sort_keys=True) for v in value)
    return value


def replay(case_or_path: str, repo: str | None = None, traces_dir: str = "traces", only_valid: bool = True,
           progress=None) -> ReplayResult:
    path = find_evidence_file(case_or_path, traces_dir)
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    case = Case.model_validate(data["case"]) if data.get("case") else Case(case_id=data["case_id"], type="pr")
    repo = repo or data.get("repo")
    judge = None
    if repo and os.path.isdir(repo):
        judge = Judge(repo, language=data.get("language"))
        judge.probes.update(data.get("probes") or {})
    result = ReplayResult(case_id=data["case_id"])
    for ev in data.get("evidence", []):
        kind = ev["kind"]
        row = {"evidence_id": ev["evidence_id"], "kind": kind, "outcome": "skipped", "detail": ""}
        if only_valid and not ev.get("valid", True):
            row["detail"] = "recorded as invalid; not a fact"
        else:
            try:
                fresh = _rerun(judge, kind, ev.get("inputs", {}), case)
                fields = KEY_FIELDS.get(kind)
                if not fields:
                    raise RuntimeError(f"no comparison fields for {kind}")
                diffs = [
                    k for k in fields
                    if k not in fresh or k not in ev["result"]
                    or _norm(fresh[k]) != _norm(ev["result"][k])
                ]
                row["outcome"] = "mismatch" if diffs else "match"
                row["detail"] = "; ".join(f"{k}: recorded={ev['result'].get(k)!r} now={fresh.get(k)!r}"
                                          for k in diffs)[:300] or ", ".join(
                    f"{k}={str(fresh.get(k))[:40]}" for k in KEY_FIELDS.get(kind, []))
            except Exception as exc:
                row["detail"] = f"{type(exc).__name__}: {exc}"[:200]
        result.rows.append(row)
        if progress:
            progress(row)
    return result
