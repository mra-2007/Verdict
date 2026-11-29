"""Renders a Verdict as Markdown for GitHub comments, incident issues and draft PRs."""
from __future__ import annotations

from ..agents.untrusted import redact_secrets
from ..models import Case, Finding, FindingCategory as C, FindingVerdict as V, Verdict

ICON = {
    C.CLAIM_FALSE: "❌", C.CLAIM_VERIFIED: "✅", C.CLAIM_UNVERIFIABLE: "❓", C.UNDECLARED_BEHAVIOUR_CHANGE: "🚨",
    C.WEAK_TESTS: "⚠️", C.FLAKY_TEST: "🎲", C.CULPRIT_COMMIT: "🎯", C.DEPENDENCY_BREAK: "📦", C.INFRA_FAILURE: "🏗️",
    C.INJECTION_ATTEMPT: "🛡️", C.INCIDENT_CAUSE: "🚨", C.SUPPLY_CHAIN_RISK: "☣️", C.SECRET_EXPOSURE: "🔐",
    C.ENVIRONMENT_DEPENDENT_FAILURE: "🌍", C.ISSUE_TRIAGE: "📋", C.REAL_BUG: "🐞",
}
VERDICT_TEXT = {V.PROVEN: "**proven**", V.DISPROVEN: "disproven", V.CANNOT_VERIFY: "cannot verify",
                V.INCONCLUSIVE: "inconclusive", V.INFO: "info"}
ORDER = {V.PROVEN: 0, V.DISPROVEN: 1, V.INCONCLUSIVE: 2, V.CANNOT_VERIFY: 3, V.INFO: 4}
SEVERITY = [C.SUPPLY_CHAIN_RISK, C.SECRET_EXPOSURE, C.INJECTION_ATTEMPT, C.CLAIM_FALSE, C.INCIDENT_CAUSE,
            C.UNDECLARED_BEHAVIOUR_CHANGE, C.REAL_BUG, C.CULPRIT_COMMIT, C.WEAK_TESTS]


def _cell(text: str, limit: int = 400) -> str:
    text = " ".join(str(text or "").split())
    if len(text) > limit:
        text = text[:limit - 1] + "…"
    return text.replace("|", "\\|") or "—"


def _sort_key(f: Finding):
    sev = SEVERITY.index(f.category) if f.category in SEVERITY else len(SEVERITY)
    return (ORDER[f.verdict], sev)


def render_comment(verdict: Verdict, case: Case | None = None) -> str:
    status = verdict.status.value
    head = {"complete": "Verdict", "inconclusive": "Verdict (inconclusive)", "stopped": "Verdict (stopped by kill switch)",
            "errored": "Verdict (errored)"}.get(status, "Verdict")
    proven = [f for f in verdict.findings if f.verdict == V.PROVEN]
    lines = [f"## 🧑‍⚖️ {head}", "", _cell(verdict.summary, 900), ""]
    if verdict.findings:
        lines += [f"**{len(proven)} proven** of {len(verdict.findings)} finding(s). "
                  "Facts are written by code from experiments that actually ran; the AI's interpretation is "
                  "shown separately.", "",
                  "| | Finding | Result | Fact (proven by code) | AI assessment | Evidence |",
                  "|---|---|---|---|---|---|"]
        for f in sorted(verdict.findings, key=_sort_key):
            obj = f" · Skeptic: {'; '.join(f.objections)}" if f.objections else ""
            conf = f" ({f.confidence:.0%})" if f.assessment and f.verdict != V.INFO else ""
            lines.append(f"| {ICON.get(f.category, '•')} | {_cell(f.title or f.category.value, 120)}"
                         f"<br><sub>{f.category.value}</sub> | {VERDICT_TEXT[f.verdict]} | {_cell(f.fact)} | "
                         f"{_cell(f.assessment, 300)}{conf}{_cell(obj, 200) if obj else ''} | "
                         f"{', '.join(f.evidence_ids) or '—'} |")
        lines.append("")
    else:
        lines += ["No finding could be proven.", ""]
    rec = (verdict.triage or {}).get("author_record")
    if rec:
        bits = [f"{rec['claims_false']} of {rec['claims_checked']} checked claims were false"] if rec.get(
            "claims_checked") else []
        if rec.get("injections"):
            bits.append(f"{rec['injections']} PR(s) with instructions aimed at AI reviewers")
        if rec.get("regressions"):
            bits.append(f"{rec['regressions']} returning bug(s)")
        lines += [f"📒 **Track record of `{_cell(rec['author'], 60)}` on this project** "
                  f"({rec['prs']} earlier PR(s), proven by code): " + ("; ".join(bits) or "no problems proven")
                  + (". Reviewed more deeply because of it." if rec.get("poor") else "."), ""]
    if "verdict:needs-human-review" in verdict.labels:
        lines += ["> ⚠️ **Human review required.** Verdict found proven risks above. It will not approve or merge; "
                  "a maintainer must decide.", ""]
    proofs = [f for f in verdict.findings if f.reproduce]
    if proofs:
        lines += ["**Check it yourself** (no Verdict needed; run in the repository at each commit):", "", "```"]
        lines += [f"# {f.finding_id}: {_cell(f.title, 80)}\n{f.reproduce}" for f in proofs[:6]]
        lines += ["```", ""]
    vaccines = [f for f in verdict.findings if f.vaccine and f.vaccine.get("path")]
    regs = [f for f in verdict.findings if f.regression_test]
    if vaccines or regs:
        bits = []
        if regs:
            bits.append(f"{len(regs)} test(s) generated from the proofs above (verified: "
                        + ", ".join(f"`{f.regression_test['path'].rsplit('/', 1)[-1]}` "
                                    f"{f.regression_test['transition']}" for f in regs) + ")")
        if vaccines:
            bits.append(f"{len(vaccines)} test(s) that pass on this PR and catch planted bugs the suite missed")
        lines += [f"🧪 **Draft PR with verified tests:** {'; '.join(bits)}.", ""]
    if verdict.fix:
        from ..agents.fixit import describe
        fx = {**verdict.fix, "files": {p: "" for p in verdict.fix.get("paths", [])}}
        lines += [f"🔧 **Verified fix in the draft PR** (AI wrote it, code proved it): {_cell(describe(fx), 700)}", ""]
    if verdict.hypotheses:
        lines += ["<details><summary>Hypotheses the agents investigated</summary>", ""]
        lines += [f"- `{h.id}` {h.status.value} ({h.confidence:.2f}) {_cell(h.text, 200)}"
                  for h in verdict.hypotheses[:20]]
        lines += ["", "</details>", ""]
    c = verdict.cost
    lines += ["---", f"<sub>Case `{verdict.case_id}` · {c.calls} AI calls · {c.tokens_in + c.tokens_out} tokens · "
                     f"~${c.est_usd:.4f} · models: {', '.join(c.models) or 'none'} · "
                     f"evidence sha256 `{(verdict.evidence_sha256 or '')[:12]}` · "
                     f"re-check every fact without AI: `verdict replay {verdict.case_id}` · "
                     f"Verdict never approves, merges or deploys.</sub>"]
    return redact_secrets("\n".join(lines))


def render_answer(verdict: Verdict, case: Case) -> str:
    """Reply to a maintainer's '@verdict <question>' comment: AI answer limited to the evidence + proven facts."""
    who = _cell(str(case.meta.get("question_by") or "maintainer"), 40)
    question = _cell(str(case.meta.get("question") or ""), 300)
    proven = [f for f in verdict.findings if f.verdict == V.PROVEN]
    other = [f for f in verdict.findings if f.verdict != V.PROVEN]
    lines = [f"### 🔎 Verdict's answer to @{who}", "", f"> {question}", "",
             f"**Answer** (AI, limited to what the evidence below shows): {_cell(verdict.summary, 800)}", ""]
    if proven:
        lines += ["**Proven by running code:**", ""]
        lines += [f"- {_cell(f.fact, 400)} *(evidence {', '.join(f.evidence_ids) or '-'})*" for f in proven[:6]]
        lines.append("")
    else:
        lines += ["**Nothing was proven either way** by the experiments run; treat the answer above as unverified.", ""]
    if other:
        lines += ["<details><summary>Not proven</summary>", ""]
        lines += [f"- {f.verdict.value}: {_cell(f.title or f.category.value, 120)}" for f in other[:6]]
        lines += ["", "</details>", ""]
    proofs = [f for f in proven if f.reproduce]
    if proofs:
        lines += ["**Check it yourself:**", "", "```"] + [f.reproduce for f in proofs[:4]] + ["```", ""]
    c = verdict.cost
    lines += ["---", f"<sub>Case `{verdict.case_id}` · {c.calls} AI calls · evidence sha256 "
                     f"`{(verdict.evidence_sha256 or '')[:12]}` · only owners, members and collaborators can ask · "
                     f"Verdict never approves, merges or deploys.</sub>"]
    return redact_secrets("\n".join(lines))


def render_incident_issue(verdict: Verdict, case: Case | None = None) -> tuple[str, str]:
    alert = case.alert if case else None
    if case is not None and getattr(case.type, "value", case.type) == "build_failure":
        branch = (case.meta or {}).get("branch") or "the default branch"
        title = f"[verdict] CI failed on {branch}: {verdict.summary[:90]}"
        body = [f"**Verdict investigated a failed CI run on `{branch}`** (commit `{(case.head_ref or '')[:10]}`). "
                "Nothing was pushed: any fix is a draft PR for a human to review.", ""]
        body.append(render_comment(verdict, case))
        return redact_secrets(title), redact_secrets("\n".join(body))
    title = f"[verdict] Incident: {alert.service + ' ' if alert and alert.service else ''}" \
            f"{alert.error_type if alert and alert.error_type else verdict.case_id}"
    body = ["**First response by Verdict.** A human on call makes every irreversible decision (rollback, deploy).", ""]
    if alert:
        body += [f"- Service: `{_cell(alert.service, 60)}` · severity: {_cell(alert.severity, 20)}",
                 f"- Error: `{_cell(alert.error_type, 60)}` {_cell(alert.message, 200)}", ""]
    body.append(render_comment(verdict, case))
    return redact_secrets(title), redact_secrets("\n".join(body))


def render_draft_pr(verdict: Verdict, files: dict[str, str]) -> tuple[str, str]:
    fix = verdict.fix or {}
    tests = len(files) - len(fix.get("paths", []))
    title = ((f"[verdict] verified fix + {tests} test(s) for {verdict.case_id}" if tests else
              f"[verdict] verified fix for {verdict.case_id}") if fix else
             f"[verdict] {len(files)} verified test(s) for gaps found in {verdict.case_id}")
    lines = ["Tests written by Verdict and verified by running them. Vaccine tests pass on the reviewed code and "
             "catch planted bugs the existing tests missed; contract tests turn proven findings into checks. "
             "Review before merging; Verdict never merges.", ""]
    if fix:
        from ..agents.fixit import describe
        how = {"verify_fix": ("**Fix (written by AI, proved by code)**", "The AI wrote the change; Verdict then applied "
                              "it on top of the PR, re-ran every expectation and the test suite, and rejected edits to tests."),
               "verify_patch": ("**Fix (written by the Build Doctor, proved by code)**", "Verdict applied the patch: the "
                                "failing test and the test suite pass with it, and no test was weakened."),
               "verify_revert": ("**Revert (proved by code)**", "A git revert of the culprit commit: Verdict checked that "
                                 "the failing check passes and the test suite passes after it.")}
        head, why = how.get(fix.get("kind"), how["verify_fix"])
        lines = [head + " - " + _cell(describe({**fix, "files": {p: "" for p in fix.get("paths", [])}}), 600),
                 "", why + " Review before merging; Verdict never merges.", ""]
    for f in verdict.findings:
        if f.vaccine and f.vaccine.get("path"):
            lines.append(f"- `{f.vaccine['path']}` — {_cell(f.fact, 250)} (evidence {f.vaccine.get('evidence_id')})")
        if f.regression_test:
            t = f.regression_test
            what = ("passes on the base branch and **fails on this PR** (it catches this change)" if t["kind"] ==
                    "regression" else "fails today and **passes once the promised fix really exists**")
            lines.append(f"- `{t['path']}` — generated from a proven contract; {what} "
                         f"(evidence {t['evidence_id']}). {_cell(f.title, 120)}")
    return title, redact_secrets("\n".join(lines))
