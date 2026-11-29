"""Proof graph: claim -> experiment -> verdict, drawn as a Mermaid diagram GitHub renders inside the comment.

Every arrow is real: a verdict node points back to the evidence records that decided it, and each evidence
record to what was being checked (the pull request's own claims, or another reviewer's comment). Labels are
short, masked and quote-free, so nothing hostile from the PR or a comment can break out of the diagram.
"""
from __future__ import annotations

import re
from typing import Any

from ..agents.untrusted import mask_codes

MAX_FINDINGS = 8
MAX_COMMENTS = 6

_KIND = {"run_old_tests_on_new": "old tests on new code", "mutate": "planted bugs", "api_diff": "API diff",
         "static_diff_check": "diff scan", "solver_diff": "SMT solver search", "shadow_replay": "replayed real calls",
         "verify_fix": "fix verified", "verify_patch": "patch verified", "verify_revert": "revert verified",
         "run_tests": "tests", "compare_before_after": "test before/after", "rerun": "re-runs (flaky?)",
         "parse_ci_log": "CI log", "verify_vaccine": "new test verified"}
_SOURCE = {"claim check": "claim check", "referee check": "referee", "question check": "question check"}


def evidence_label(ev) -> str:
    """A short label for one evidence record (kind + the call or result that matters)."""
    kind = getattr(ev.kind, "value", ev.kind)
    inputs, result = ev.inputs or {}, ev.result or {}
    if kind == "check_contracts":
        calls = [c.get("call", "") for c in inputs.get("contracts", [])]
        word = _SOURCE.get(inputs.get("source", ""), "ran calls")
        return f"{word}: {calls[0]}" + (f" +{len(calls) - 1}" if len(calls) > 1 else "") if calls else word
    if kind == "divergence":
        return f"line trace: {inputs.get('call', '')}"
    if kind == "bisect":
        return f"bisect: first bad {str(result.get('first_bad') or '')[:7]}"
    return _KIND.get(kind, kind.replace("_", " "))


def _label(text: Any, limit: int = 48) -> str:
    """Mermaid-safe label: no quotes, brackets or pipes; codes masked; short."""
    text = mask_codes(" ".join(str(text or "").split())).replace("[bot]", " bot")
    # inside a quoted label only a quote can end the string; also drop what could start HTML, entities or markdown
    text = re.sub(r"[\"`|<>{}#;\\]", "", text)
    return (text[:limit - 1] + "…") if len(text) > limit else (text or "—")


def _id(prefix: str, raw: Any) -> str:
    return prefix + re.sub(r"\W", "_", str(raw))[:20]


def mermaid(verdict, case=None) -> str | None:
    """The diagram source, or None when there is nothing to draw."""
    from ..agents.referee import ICON as R_ICON
    from ..models import FindingVerdict as V
    findings = [f for f in verdict.findings if f.evidence_ids][:MAX_FINDINGS]
    refs = [r for r in (verdict.referee or []) if r.get("status") not in ("opinion", "untested")][:MAX_COMMENTS]
    if not findings and not refs:
        return None
    index = verdict.evidence_index or {}
    lines = ["flowchart LR",
             "classDef bad fill:#fdecea,stroke:#d93025,color:#202124",
             "classDef good fill:#e6f4ea,stroke:#188038,color:#202124",
             "classDef ev fill:#e8f0fe,stroke:#1a73e8,color:#202124",
             "classDef src fill:#f1f3f4,stroke:#5f6368,color:#202124",
             "classDef warn fill:#fef7e0,stroke:#e37400,color:#202124"]
    nodes: dict[str, str] = {}
    edges: list[str] = []

    def node(nid: str, text: str, cls: str) -> str:
        if nid not in nodes:
            nodes[nid] = f'{nid}["{_label(text)}"]:::{cls}'
        return nid

    def ev_node(eid: str) -> str:
        meta = index.get(eid) or {}
        return node(_id("E", eid), f"{eid} {meta.get('label') or 'experiment'}", "ev")

    if findings:
        number = getattr(case, "pr_number", None) if case is not None else None
        src = node("SRC", f"pull request {number}" if number else "the change", "src")
        for f in findings:
            proven = f.verdict == V.PROVEN
            fid = node(_id("F", f.finding_id), f"{'proven' if proven else f.verdict.value}: {f.title or f.category.value}",
                       "bad" if proven else "warn")
            for eid in f.evidence_ids[:3]:
                e = ev_node(eid)
                edges.append(f"{src} --> {e}")
                edges.append(f"{e} --> {fid}")
            d = f.divergence or {}
            step = (d.get("divergence") or {}).get("new_step") or {}
            if step.get("where"):
                edges.append(f"{fid} -. where .-> " + node(_id("D", f.finding_id), f"splits at {step['where']}", "warn"))
    for r in refs:
        status = r.get("status", "")
        said = r.get("excerpt") or ("instructions aimed at AI, not shown" if status == "injection" else "comment")
        cid = node(_id("C", r["id"]), f"{r.get('author', '')}: {said}", "src")
        vid = node(_id("V", r["id"]), f"{R_ICON.get(status, '')} {status.replace('_', ' ')}",
                   "good" if status == "confirmed" else ("bad" if status in ("refuted", "injection") else "warn"))
        evs = r.get("evidence_ids") or []
        if not evs and r.get("missing"):
            sym = node(_id("S", r["id"]), f"code search: {r['missing'][0]} not found", "ev")
            edges += [f"{cid} --> {sym}", f"{sym} --> {vid}"]
        elif not evs:
            edges.append(f"{cid} --> {vid}")
        for eid in evs[:2]:
            e = ev_node(eid)
            edges.append(f"{cid} --> {e}")
            edges.append(f"{e} --> {vid}")
    seen: set[str] = set()
    uniq = [e for e in edges if not (e in seen or seen.add(e))]
    return "\n".join(lines + list(nodes.values()) + uniq)


def section(verdict, case=None) -> list[str]:
    src = mermaid(verdict, case)
    if not src:
        return []
    return ["<details><summary>🕸️ Proof graph: what was checked, by which experiment, and the verdict</summary>", "",
            "```mermaid", src, "```", "", "Grey: what was claimed · blue: experiments run by code · red/green/yellow: "
            "verdicts decided by code.", "", "</details>", ""]
