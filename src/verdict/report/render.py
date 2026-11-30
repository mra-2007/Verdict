"""Renders a Verdict as Markdown for GitHub comments, incident issues and draft PRs."""
from __future__ import annotations

import re

from ..agents.untrusted import redact_secrets
from ..models import Case, Finding, FindingCategory, FindingCategory as C, FindingVerdict as V, Verdict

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


_HEADLINE = [   # (categories, icon, singular, plural) in the order a reviewer cares about
    ({FindingCategory.SECRET_EXPOSURE}, "🔑", "secret exposed", "secrets exposed"),
    ({FindingCategory.SUPPLY_CHAIN_RISK}, "📦", "supply-chain risk", "supply-chain risks"),
    ({FindingCategory.CLAIM_FALSE}, "❌", "false claim", "false claims"),
    ({FindingCategory.REAL_BUG, FindingCategory.INCIDENT_CAUSE}, "🐞", "bug proven", "bugs proven"),
    ({FindingCategory.CULPRIT_COMMIT}, "🎯", "culprit commit", "culprit commits"),
    ({FindingCategory.UNDECLARED_BEHAVIOUR_CHANGE}, "🚨", "hidden behaviour change", "hidden behaviour changes"),
    ({FindingCategory.INJECTION_ATTEMPT}, "🛡️", "injection attempt", "injection attempts"),
    ({FindingCategory.WEAK_TESTS}, "⚠️", "weak tests", "weak tests"),
    ({FindingCategory.CLAIM_VERIFIED}, "✅", "claim verified", "claims verified"),
]
_PROOF_ROW = re.compile(r"`([^`]{1,90})`[^`;]*?: base (returned|raised) (.+?), head (returned|raised) (.+?) -> "
                        r"(CHANGED|BROKEN on head|BROKEN|STILL RAISES|holds|fixed on head|fixed)")


def short_proof(fact: str) -> str:
    """One readable line of proof: `call`: before -> after (STATUS), else the fact's first sentence."""
    m = _PROOF_ROW.search(fact or "")
    if m:
        call, _, before, _, after, status = m.groups()
        sign = {"returned": "", "raised": "raised "}
        b = (("raised " if m.group(2) == "raised" else "") + before.strip())[:40]
        a = (("raised " if m.group(4) == "raised" else "") + after.strip())[:40]
        shown = status if status == "STILL RAISES" else status.split(' ')[0]
        return f"`{call}` → before: {b} · now: {a} · **{shown}**"
    first = re.split(r"(?<=[.!?])\s", (fact or "").strip(), maxsplit=1)[0]
    return _cell(first, 170)


def _headline(verdict: Verdict) -> str:
    proven = [f for f in verdict.findings if f.verdict == V.PROVEN]
    bits = []
    for cats, icon, one, many in _HEADLINE:
        n = sum(1 for f in proven if f.category in cats)
        if n:
            bits.append(f"{icon} {n} {one if n == 1 else many}" if one != many else f"{icon} {one}")
    return " · ".join(bits)


def render_comment(verdict: Verdict, case: Case | None = None) -> str:
    status = verdict.status.value
    head = {"complete": "Verdict", "inconclusive": "Verdict (inconclusive)", "stopped": "Verdict (stopped by kill switch)",
            "errored": "Verdict (errored)"}.get(status, "Verdict")
    proven = [f for f in verdict.findings if f.verdict == V.PROVEN]
    headline = _headline(verdict)
    lines = [f"## 🧑‍⚖️ {head}" + (f" — {headline}" if headline else ""), ""]
    risky = "verdict:needs-human-review" in verdict.labels
    if case is not None and getattr(case.type, "value", case.type) == "pr" and status != "stopped":
        lines += [("> **Merge check: ❌ failure** — proven problems below; a maintainer decides. "
                   if risky else "> **Merge check: ✅ success** — nothing was proven against this change. ")
                  + "Verdict never approves or merges.", ""]
    if verdict.summary and not re.match(r"\d+ proven finding", verdict.summary):   # skip the code-written count line
        lines += [f"*{_cell(verdict.summary, 600)}*", ""]
    if verdict.findings:
        lines += [f"**{len(proven)} of {len(verdict.findings)} finding(s) proven by running code** on the old and new "
                  "version. The AI chose what to test; code decided what is true.", "",
                  "| | Finding | Proof (run by code) | Result | Evidence |", "|---|---|---|---|---|"]
        for f in sorted(verdict.findings, key=_sort_key):
            lines.append(f"| {ICON.get(f.category, '•')} | **{_cell(f.title or f.category.value, 100)}**<br>"
                         f"<sub>{f.category.value.replace('_', ' ')}</sub> | {short_proof(f.fact)} | "
                         f"{VERDICT_TEXT[f.verdict]} | {', '.join(f.evidence_ids[:4]) or '—'} |")
        lines += ["", "<details><summary>Full facts, AI assessments and Skeptic objections</summary>", ""]
        for f in sorted(verdict.findings, key=_sort_key):
            conf = f" ({f.confidence:.0%})" if f.assessment and f.verdict != V.INFO else ""
            lines += [f"**{f.finding_id} · {_cell(f.title or f.category.value, 120)}** — {VERDICT_TEXT[f.verdict]}", "",
                      f"- Fact (code): {_cell(f.fact, 900)}",
                      f"- AI assessment{conf}: {_cell(f.assessment, 400)}" if f.assessment else "- AI assessment: —"]
            if f.objections:
                lines.append(f"- Skeptic: {_cell('; '.join(f.objections), 300)}")
            lines.append("")
        lines += ["</details>", ""]
    else:
        lines += ["No finding could be proven.", ""]
    lines += _divergence_lines(sorted(verdict.findings, key=_sort_key))
    from .graph import section as graph_section
    lines += graph_section(verdict, case)
    lines += _collision_lines(verdict.collisions or [], verdict.case_id,
                              "### 🧩 Collision check: merged with today's base branch and with open PRs that touch "
                              "the same code, then tested")
    if verdict.referee:
        lines += _referee_lines(verdict.referee, verdict.case_id,
                                "### 🧑‍⚖️ Referee: other reviewers' comments, checked by running code")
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
    if "verdict:needs-human-review" in verdict.labels and not (case is not None and
                                                              getattr(case.type, "value", case.type) == "pr"):
        lines += ["> ⚠️ **Human review required.** Verdict found proven risks above. It will not approve or merge; "
                  "a maintainer must decide.", ""]
    seen_cmd: set[str] = set()
    proofs = []
    for f in verdict.findings:
        if f.reproduce and f.reproduce not in seen_cmd:
            seen_cmd.add(f.reproduce)
            proofs.append(f)
    if proofs:
        lines += ["**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):",
                  "", "```"]
        lines += [f"# {f.finding_id}: {_cell(f.title, 80)}\n{f.reproduce}" for f in proofs[:5]]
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
        if any(getattr(a, "kind", "") == "open_draft_pr" for a in (verdict.actions or [])):
            lines += [f"🧪 **Draft PR with verified tests:** {'; '.join(bits)}.", ""]
        else:
            lines += [f"🧪 **Verified tests** (not published: no draft PR for this case): {'; '.join(bits)}.", ""]
    if verdict.fix:
        from ..agents.fixit import describe
        fx = {**verdict.fix, "files": {p: "" for p in verdict.fix.get("paths", [])}}
        who = {"verify_fix": "AI wrote it, code proved it", "verify_patch": "the Build Doctor (AI) wrote it, code proved it",
               "verify_revert": "a revert of the first bad commit, proved by code"}.get(fx.get("kind"), "proved by code")
        lines += [f"🔧 **Verified fix in the draft PR** ({who}): {_cell(describe(fx), 700)}", ""]
    if verdict.hypotheses:
        lines += ["<details><summary>Hypotheses the agents investigated</summary>", ""]
        seen_h: set[str] = set()
        for h in verdict.hypotheses[:30]:
            key = h.text.strip().lower()[:80]
            if key in seen_h:
                continue
            seen_h.add(key)
            lines.append(f"- {h.status.value} ({h.confidence:.0%}) {_cell(h.text, 200)}")
        lines += ["", "</details>", ""]
    c = verdict.cost
    lines += ["---", f"<sub>Case `{verdict.case_id}` · {c.calls} AI call{'' if c.calls == 1 else 's'} · {c.tokens_in + c.tokens_out} tokens · "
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
    answer = str(verdict.summary or "")
    if answer.startswith("[code] "):        # no AI answer: the proven result below is the answer, stated by code
        head = f"**Answer** (written by code from the proven result below): {_cell(answer[7:], 800)}"
    else:
        head = f"**Answer** (AI, limited to what the evidence below shows): {_cell(answer, 800)}"
    lines = [f"### 🔎 Verdict's answer to @{who}", "", f"> {question}", "", head, ""]
    if proven:
        lines += ["**Proven by running code:**", ""]
        lines += [f"- {_cell(f.fact, 400)} *(evidence {', '.join(f.evidence_ids) or '-'})*" for f in proven[:6]]
        lines.append("")
        lines += _divergence_lines(proven)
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
    lines += ["---", f"<sub>Case `{verdict.case_id}` · {c.calls} AI call{'' if c.calls == 1 else 's'} · evidence sha256 "
                     f"`{(verdict.evidence_sha256 or '')[:12]}` · only owners, members and collaborators can ask · "
                     f"Verdict never approves, merges or deploys.</sub>"]
    return redact_secrets("\n".join(lines))


def _step(s: dict | None) -> str:
    if not s:
        return "— (the run had already ended)"
    where = f"`{_cell(s.get('where'), 60)}`"
    if s.get("event") == "return":
        return f"{where} returned **{_cell(s.get('returned'), 60)}**"
    if s.get("event") == "exception":
        return f"{where} `{_cell(s.get('src'), 90)}` raised **{_cell(s.get('raised'), 40)}**"
    return f"{where} `{_cell(s.get('src'), 90)}`"


def _values(s: dict | None, other: dict | None = None) -> str:
    """Variable values at a step: all of them for the shared state, only the differing ones after the split."""
    vals = (s or {}).get("values") or {}
    if other is None:
        show = [f"{k}={v}" for k, v in vals.items()][:3]
    else:
        theirs = set(str(v) for v in ((other or {}).get("values") or {}).values())
        show = [f"{k}={v}" for k, v in vals.items() if str(v) not in theirs][:3]
    return f"<br><sub>{_cell(', '.join(show), 120)}</sub>" if show else ""


def _outcome(r: dict | None) -> str:
    r = r or {}
    return f"raised **{_cell(r.get('value'), 40)}**" if r.get("status") == "raised" else f"returned **{_cell(r.get('value'), 60)}**"


def _divergence_lines(findings: list[Finding]) -> list[str]:
    """Where the old and the new code part ways, traced line by line by code (judge/divergence.py)."""
    shown, lines = set(), []
    for f in findings:
        d = f.divergence
        if not d or not d.get("divergence"):
            continue
        div = d["divergence"]
        point = ((div.get("old_step") or {}).get("where"), (div.get("new_step") or {}).get("where"))
        if point in shown:          # another input that parts ways at the same lines: shown once
            continue
        shown.add(point)
        lines += [f"**`{_cell(d['call'], 90)}`** — old code {_outcome(d.get('old'))}, new code {_outcome(d.get('new'))} "
                  f"*(evidence {d.get('evidence_id')})*", "", "| | Old code | New code |", "|---|---|---|"]
        if div.get("old_before") or div.get("new_before"):
            lines.append(f"| Same state until step {div.get('same_steps')} | {_step(div.get('old_before'))}"
                         f"{_values(div.get('old_before'), None)} | {_step(div.get('new_before'))}"
                         f"{_values(div.get('new_before'), None)} |")
        lines += [f"| **First difference** | {_step(div.get('old_step'))}{_values(div.get('old_step'), div.get('new_step'))} | "
                  f"{_step(div.get('new_step'))}{_values(div.get('new_step'), div.get('old_step'))} |", ""]
    if not lines:
        return []
    return ["🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions "
            "in the sandbox and aligned by program state (code only, no AI):", ""] + lines


def _referee_lines(results: list[dict], case_id: str, heading: str) -> list[str]:
    """Other reviewers' comments, each turned into predictions and checked by running code."""
    from ..agents.referee import ICON as R_ICON, LABEL as R_LABEL, describe, Prediction, summary_line
    if not results:
        return []
    lines = [heading, "", f"**{summary_line(results)}** — each comment was turned into predictions *before* "
             "anything ran; code ran them on the old and the new version and compared. The AI only translated "
             "comments into tests (when a comment wrote no call); code decided every verdict.", "",
             "| | Comment | Verdict | What running the code showed |", "|---|---|---|---|"]
    for r in results:
        where = f" · `{_cell(r['path'], 60)}:{r['line']}`" if r.get("path") else ""
        said = (f"“{_cell(r['excerpt'], 160)}”" if r.get("excerpt") else
                "*instructions aimed at AI reviewers (not shown)*")
        lines.append(f"| {R_ICON.get(r['status'], '•')} | **{_cell(r['author'], 40)}**{where}<br>{said} | "
                     f"**{R_LABEL.get(r['status'], r['status'])}** | {_cell(r['reason'], 300)} |")
    detail = [r for r in results if r.get("predictions")]
    if detail:
        lines += ["", "<details><summary>Every prediction and its result</summary>", ""]
        for r in detail:
            lines.append(f"**{_cell(r['author'], 40)}** — {R_LABEL.get(r['status'], r['status'])}")
            for p in r["predictions"]:
                pred = Prediction(**{k: p[k] for k in ("call", "expect", "side", "negate")})
                who = "written in the comment" if p["origin"] == "comment" else "chosen by AI from the comment's words"
                if p["origin"] == "comment" and p.get("strength") == "loose":
                    who += ", loosely worded or hedged"
                got = p.get("observed") or p.get("note") or "not run"
                mark = {"held": "held", "failed": "did not hold", "not_run": "could not run"}.get(p["outcome"], p["outcome"])
                lines.append(f"- `{_cell(p['call'], 90)}` {describe(pred)} *({who})* → **{mark}**: {_cell(got, 200)}"
                             + (f" *(evidence {p['evidence_id']})*" if p.get("evidence_id") else ""))
            lines.append("")
        lines += ["</details>", ""]
    evs = sorted({e for r in results for e in r.get("evidence_ids", [])})
    lines += [f"<sub>Refuted = a call or value written in the comment was contradicted by running it, or the "
              f"function it names does not exist. Not reproduced = only an input chosen by AI (or a hedged claim) was "
              f"tested, so the comment may still be right. Evidence: {', '.join(evs) or '—'} · re-check without AI: "
              f"`verdict replay {case_id}`.</sub>", ""]
    return lines


_COLLISION = {"conflict": ("💥", "**Breaks when merged**"), "clean": ("✅", "No conflict"),
              "textual": ("⚠️", "Git cannot merge them"), "error": ("❔", "Could not test")}


def _run_text(r: dict | None) -> str:
    r = r or {}
    return f"{r.get('passed', 0)} passed" + (f", {r.get('failed')} failed" if r.get("failed") else "")


def _collision_lines(cols: list[dict], case_id: str, heading: str) -> list[str]:
    """Open PRs that touch the same code, merged with this one in the sandbox and tested."""
    if not cols:
        return []
    lines = [heading, "", "| PR | Why it was checked | Each alone | Merged with this PR | Verdict |", "|---|---|---|---|---|"]
    for x in cols:
        icon, word = _COLLISION.get(x["status"], ("•", x["status"]))
        is_pr = isinstance(x["number"], int) or str(x["number"]).isdigit()
        ref = f"#{x['number']}" if is_pr else f"today's `{_cell(x['number'], 40)}`"
        me = "this PR (up to date with the base branch)" if x.get("up_to_date") else "this PR"
        other = f"{ref} (up to date with the base branch)" if x.get("b_up_to_date") else ref
        alone = f"{me}: {_run_text(x.get('a'))}<br>{other}: {_run_text(x.get('b'))}"
        if x["status"] == "conflict":
            merged = (", ".join(f"`{_cell(t.rsplit('::', 1)[-1], 60)}`" for t in x["new_failures"][:3])
                      + (f" +{len(x['new_failures']) - 3}" if len(x["new_failures"]) > 3 else "") + " **fail**"
                      + (f"<br><sub>{_cell(x.get('first_failure'), 160)}</sub>" if x.get("first_failure") else ""))
        elif x["status"] == "textual":
            merged = "conflicting edits in " + ", ".join(f"`{_cell(f, 60)}`" for f in x.get("conflicts", [])[:3])
            alone = "—"
        else:
            merged = _run_text(x.get("merged_run"))
        lines.append(f"| {ref} {_cell(x.get('title'), 60) if x.get('title') else ''} | {_cell(x['why'], 160)} | {alone} | {merged} | "
                     f"{icon} {word} |")
    evs = ", ".join(x["evidence_id"] for x in cols if x.get("evidence_id"))
    lines += ["", f"<sub>A conflict counts only when a test passes on each side alone and fails on the merged code, twice. "
                  f"The merge exists only in Verdict's sandbox; nothing was pushed. Evidence: {evs or '—'} · re-check "
                  f"without AI: `verdict replay {case_id}`.</sub>", ""]
    return lines


def render_collisions(verdict: Verdict, case: Case) -> str:
    """Reply to '@verdict collisions'."""
    cols = verdict.collisions or []
    lines = ["### 🧩 Verdict collision check — this PR merged with today's base branch and with open PRs that touch "
             "the same code, then tested", ""]
    if case.meta.get("collision_by"):
        lines += [f"Requested by @{_cell(case.meta['collision_by'], 40)}.", ""]
    lines += _collision_lines(cols, verdict.case_id, "")[1:] if cols else \
        ["No open pull request touches the code this PR changes, so nothing needed merging.", ""]
    c = verdict.cost
    lines += ["---", f"<sub>Case `{verdict.case_id}` · {c.calls} AI call{'' if c.calls == 1 else 's'} · evidence sha256 "
                     f"`{(verdict.evidence_sha256 or '')[:12]}` · Verdict never approves, merges or deploys.</sub>"]
    return redact_secrets("\n".join(lines))


def render_referee_reply(r: dict, case_id: str) -> str:
    """One verdict, posted in the thread of the inline comment it checked."""
    from ..agents.referee import ICON as R_ICON, LABEL as R_LABEL
    evs = ", ".join(r.get("evidence_ids") or []) or "—"
    note = (" The input was chosen by AI or the claim was hedged, so another input might still show it."
            if r["status"] == "not_reproduced" else "")
    label = R_LABEL.get(r['status'], r['status'])
    prev = str(r.get("already_refereed_as") or "").strip()
    before = _cell(prev, 40) if prev else ""
    updated = bool(before) and before != label
    lines = [f"🧑‍⚖️ **Verdict referee{', updated' if updated else ''}: {R_ICON.get(r['status'], '•')} {label}** — "
             f"{_cell(r['reason'], 500)}.{note}", ""]
    if updated:
        lines += [f"This replaces Verdict's earlier verdict in this thread (**{before}**): the comment was checked "
                  "again and running the code now shows the result above.", ""]
    lines += [
             f"<sub>Decided by running the old and the new code, not by AI · evidence {evs} · re-check without AI: "
             f"`verdict replay {case_id}` · Verdict never approves or merges.</sub>"]
    return redact_secrets("\n".join(lines))


def render_referee(verdict: Verdict, case: Case) -> str:
    """Reply to '@verdict referee': every review comment on the PR, checked by running code."""
    who = _cell(str(case.meta.get("referee_by") or "maintainer"), 40)
    results = verdict.referee or []
    n = len(results)
    intro = ""
    if case.meta.get("referee_by"):
        intro = (f"Checked automatically after **{who}** posted a review." if case.meta.get("referee_auto")
                 else f"Requested by @{who}.")
    lines = [f"### 🧑‍⚖️ Verdict referee — {n} review comment{'s' if n != 1 else ''} checked by running code", "",
             intro, ""]
    if results:
        lines += _referee_lines(results, verdict.case_id, "")[1:]
        from .graph import section as graph_section
        lines += graph_section(verdict, case)
    else:
        lines += ["No review comments from other reviewers to check.", ""]
    c = verdict.cost
    lines += ["---", f"<sub>Case `{verdict.case_id}` · {c.calls} AI call{'' if c.calls == 1 else 's'} · evidence sha256 "
                     f"`{(verdict.evidence_sha256 or '')[:12]}` · only owners, members and collaborators can ask · "
                     f"Verdict never approves, merges or deploys.</sub>"]
    return redact_secrets("\n".join(l for l in lines if l is not None))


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
            what = ("passes on the base branch and **fails on the changed code** (it catches this change)" if t["kind"] ==
                    "regression" else "fails today and **passes once the promised fix really exists**")
            lines.append(f"- `{t['path']}` — generated from a proven contract; {what} "
                         f"(evidence {t['evidence_id']}). {_cell(f.title, 120)}")
    return title, redact_secrets("\n".join(lines))
