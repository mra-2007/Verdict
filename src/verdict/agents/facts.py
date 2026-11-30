"""Turns raw agent findings into `Finding`s whose `fact` is written by code from Evidence.

The model chooses categories, cites evidence and writes the assessment. Whether a
finding counts as PROVEN is decided here, by rules over the cited Evidence.
"""
from __future__ import annotations

import re
from typing import Any

from ..models import Case, Evidence, EvidenceKind, Finding, FindingCategory as C, FindingVerdict as V
from .tools import Toolbox
from .untrusted import clean, quote_present, redact_secrets


def _short(x: Any, n: int = 7) -> str:
    return str(x or "")[:n]


def _test_name(test: Any) -> str:
    t = str(test or "")
    return f"probe {t.split(':', 1)[1]}" if t.startswith("probe:") else t


def describe(ev: Evidence) -> str:
    r, i = ev.result, ev.inputs
    k = ev.kind
    env = f" with {i.get('env')}" if i.get("env") else ""
    if k == EvidenceKind.COMPARE_BEFORE_AFTER:
        return (f"`{_test_name(i.get('test'))}` result on base vs head: {r.get('base')} -> {r.get('head')}"
                f"{env} ({r.get('stable_runs')} run(s), {'stable' if r.get('stable') else 'NOT stable'}).")
    if k == EvidenceKind.RERUN:
        return f"`{_test_name(i.get('test'))}` passed {r.get('passes')}/{r.get('n')} runs on {_short(i.get('ref'))}{env}."
    if k == EvidenceKind.RUN_TESTS:
        what = f"`{_test_name(i.get('test'))}`" if i.get("test") else "the test suite"
        return (f"Running {what} on {_short(i.get('ref'))}{env}: {r.get('status')} "
                f"({r.get('passed')} passed, {r.get('failed')} failed, {r.get('errors')} errors).")
    if k == EvidenceKind.BISECT:
        if not r.get("first_bad"):
            return "Bisect could not isolate a commit."
        return (f"Bisect over {r.get('candidates')} commit(s): `{_test_name(i.get('test'))}` first fails at "
                f"{_short(r.get('first_bad'))} (\"{clean(str(r.get('first_bad_subject', '')), 80)}\").")
    if k == EvidenceKind.MUTATE:
        total = len(r.get("mutants", []))
        surv = r.get("survivors", [])[:3]
        return (f"{r.get('killed')} of {total} planted bugs in the changed lines were caught by the tests"
                + (f"; not caught: {', '.join(clean(s, 90) for s in surv)}." if surv else "."))
    if k == EvidenceKind.API_DIFF:
        parts = []
        if r.get("removed"):
            parts.append(f"removed: {', '.join(r['removed'][:5])}")
        if r.get("changed"):
            parts.append("signature changed: " + ", ".join(f"{n} {a}->{b}" for n, (a, b) in list(r['changed'].items())[:5]))
        return "Public API " + ("; ".join(parts) if parts else "unchanged") + "."
    if k == EvidenceKind.RUN_OLD_TESTS_ON_NEW:
        f, b = r.get("failing", []), r.get("already_failing_on_base", [])
        return (f"{len(f)} existing test(s) from base fail on the new code" + (f": {', '.join(f[:4])}." if f else ".")
                + (f" {len(b)} other failing test(s) also fail on the old code, so they are not counted: "
                   f"{', '.join(b[:3])}." if b else ""))
    if k == EvidenceKind.VERIFY_PATCH:
        if r.get("anti_cheat"):
            return f"Patch rejected: {'; '.join(r['anti_cheat'][:2])}."
        return (f"Patch applied={r.get('applied')}; target test: {r.get('target')}; "
                f"{r.get('suite_scope') or 'full suite'}: {r.get('suite')}"
                f" -> {'verified' if r.get('verified') else 'not verified'}.")
    if k == EvidenceKind.VERIFY_REVERT:
        return (f"Reverting {_short(i.get('commit'))}: `{_test_name(i.get('test'))}` {r.get('before')} -> "
                f"{r.get('after')} ({r.get('suite_scope') or 'full suite'} after revert: {r.get('suite_after')}).")
    if k == EvidenceKind.VERIFY_VACCINE:
        return (f"New test `{_test_name(i.get('test'))}` {r.get('head')} on head and caught {r.get('killed')} of "
                f"{r.get('total')} planted bugs -> {'verified vaccine' if r.get('verified') else 'not a vaccine'}.")
    if k == EvidenceKind.SHADOW_REPLAY:
        rec = r.get("recorded") or {}
        got = ", ".join(f"`{t}` {n} call(s)" for t, n in rec.items()) or "nothing"
        text = f"Shadow replay: the base test suite called the changed functions with real inputs ({got})"
        if r.get("untested"):
            text += f"; NO existing test calls {', '.join('`' + t + '`' for t in r['untested'])}"
        if r.get("replayed") is not None:
            text += f"; replayed {r['replayed']} call(s) on base and head: {r.get('changed', 0)} gave a different result"
        diffs = r.get("differences") or []
        if diffs:
            d = diffs[0]
            why = f" (breaks a rule base always followed: {', '.join(d['rules_broken'])})" if d.get("rules_broken") else ""
            text += f", e.g. `{clean(d['call'], 70)}`: base {clean(d.get('base'), 40)}, head {clean(d.get('head'), 50)}{why}"
        ref = f" Proof run: evidence {r['contracts_evidence']}." if r.get("contracts_evidence") else ""
        return text + "." + ref
    if k == EvidenceKind.SOLVER_DIFF:
        parts = []
        for x in r.get("results", []):
            name = f"{x.get('module')}.{x.get('func')}" if x.get("module") else str(x.get("func"))
            if x.get("skipped"):
                parts.append(f"`{name}`: not searched ({x['skipped']})")
            elif x.get("difference"):
                ok = "CONFIRMED by running it" if x.get("confirmed") else "not confirmed when run for real"
                parts.append(f"`{name}`: the solver found an input where base and head differ; simplest form "
                             f"`{clean(x.get('call') or x.get('input'), 80)}` - {ok}")
            else:
                parts.append(f"`{name}`: {x.get('note', 'no difference found')} ({x.get('searched_s')}s of search)")
        ref = f" Proof run: evidence {r['contracts_evidence']}." if r.get("contracts_evidence") else ""
        return "Solver (CrossHair/Z3) search of all inputs: " + "; ".join(parts) + "." + ref
    if k == EvidenceKind.VERIFY_FIX:
        must = "; ".join(f"`{clean(m['call'], 60)}` {'now holds' if m.get('holds') else 'still fails'}"
                         for m in r.get("must", []))
        return (f"Verdict's candidate fix applied on {_short(i.get('ref'))}: {must or 'not applied'}; "
                f"{sum(1 for x in r.get('keep', []) if x.get('holds'))}/{len(r.get('keep', []))} earlier expectations "
                f"still hold; test suite: {r.get('suite')}; verified: {r.get('verified')}.")
    if k == EvidenceKind.CHECK_CONTRACTS:
        rows = [x for x in r.get("contracts", []) if x.get("ran") or x.get("head_only")]
        if not rows:
            return "No contract could be run."
        def verdict(x):
            if x["expect"] == "same_as_base":
                return "CHANGED" if x.get("changed") else "same"
            return "holds" if x.get("holds_head") else "BROKEN on head"
        def want(x):
            e = x["expect"]
            return {"no_error": "must not raise", "same_as_base": "same as before"}.get(
                e, e.replace("raises:", "must raise ").replace("equals:", "must equal "))
        hot = [x for x in rows if verdict(x) in ("CHANGED", "BROKEN on head")]
        shown = (hot + [x for x in rows if x not in hot])[:4]
        src = i.get("source") or "agent"
        if src == "agent":
            src = "written by an agent"
        elif src == "solver":
            src = "inputs found by the solver (CrossHair/Z3 searched all inputs), then run for real"
        elif src == "shadow replay":
            src = "real inputs recorded from the repository's own tests, replayed on base and head"
        elif src == "fix check":
            src = "re-run on Verdict's fix"
        elif src == "question check":
            src = "the calls written in the maintainer's question, run by code (no AI)"
        elif src == "claim check":
            src = "Verdict's claim check: the failing call from the issue, re-run by code, no AI"
        elif src == "attack council":
            who = {m for v in (i.get("proposed_by") or {}).values() for m in v}
            src = f"proposed by the attack council, {len(who)} model(s)" if who else "proposed by the attack council"
        def fuzz_note(x):
            fz = x.get("fuzz")
            if not fz:
                return ""
            if fz.get("differing"):
                return (f" [fuzzing: {fz['differing']} of {fz['runs']} generated inputs of "
                        f"`{clean(fz['template'], 70)}` differed; smallest example shown]")
            return f" [fuzzing: {fz['runs']} generated inputs]"
        text = "; ".join(f"`{clean(x['call'], 70)}` ({want(x)}): base {clean(x['base'], 50)}, head "
                         f"{clean(x['head'], 60)} -> {verdict(x)}{fuzz_note(x)}" for x in shown)
        more = f" (+{len(rows) - len(shown)} more, {len(hot)} changed/broken in total)" if len(rows) > len(shown) else ""
        return f"Contracts run by code on base and head ({src}): {text}{more}."
    if k == EvidenceKind.STATIC_DIFF_CHECK:
        flags = r.get("flags", [])
        if not flags:
            return "Static diff check found nothing risky."
        items = [f"{f.get('type')} in {f.get('file')}" + (f" ({clean(str(f.get('line')), 70)})" if f.get("line") else "")
                 for f in flags[:5]]
        return "Static diff check (code, nothing executed) found: " + "; ".join(items) + "."
    if k == EvidenceKind.PARSE_CI_LOG:
        bits = []
        if r.get("failing"):
            bits.append("failing: " + "; ".join(clean(x, 90) for x in r["failing"][:3]))
        if r.get("expected") or r.get("received"):
            bits.append(f"{'; '.join(r.get('expected', [])[:1])} / {'; '.join(r.get('received', [])[:1])}")
        if r.get("env"):
            bits.append(f"environment: {redact_secrets(str(r['env']))}")
        if r.get("exit_code") is not None:
            bits.append(f"exit code {r['exit_code']}")
        sig = r.get("timezone_signature")
        if sig:
            off = sig.get("utc_offset_hours")
            zone = f"TZ={sig.get('tz')}" + (f" (UTC{off:+g}h on that date)" if off is not None else "")
            bits.append(f"expected {sig['expected']} but got {sig['received']} ({sig['day_shift']:+d} day) while the job "
                        f"ran with {zone}" + (": consistent with a timezone-dependent test (a UTC time near midnight "
                                               "falls on another local day)" if sig.get("consistent_with_timezone") else ""))
        return "CI log (parsed by code): " + " | ".join(bits) + "."
    return f"{k.value}: {clean(str(r), 200)}"


from ..judge.contracts import real_change as _real_change

_PICK = {
    C.CLAIM_FALSE: lambda x: (x["expect"] != "same_as_base" and not x.get("holds_head")) or _real_change(x),
    C.CLAIM_VERIFIED: lambda x: x["expect"] != "same_as_base" and x.get("holds_head"),
    C.UNDECLARED_BEHAVIOUR_CHANGE: lambda x: _real_change(x),
    C.REAL_BUG: lambda x: x.get("changed") or (x["expect"] != "same_as_base" and not x.get("holds_head")),
}


def focus_words(evs: list[Evidence], cat: C, title: str) -> set[str]:
    """Title words that pick out SOME (not all) of the relevant contract rows across the cited evidence."""
    pick = _PICK.get(cat)
    calls = [x["call"].lower() for e in evs if e.kind == EvidenceKind.CHECK_CONTRACTS and pick
             for x in e.result.get("contracts", []) if x.get("ran") and pick(x)]
    words = {w for w in re.findall(r"[a-z0-9_]+", (title or "").lower()) if len(w) >= 4}
    return {w for w in words if 0 < sum(w in c for c in calls) < len(calls)}


def describe_for(ev: Evidence, cat: C, title: str = "", focus: set[str] | None = None) -> str:
    """Like describe(), but contract evidence shows only the rows that matter for this kind of finding."""
    if ev.kind != EvidenceKind.CHECK_CONTRACTS:
        return describe(ev)
    rows = [x for x in ev.result.get("contracts", []) if x.get("ran")]
    pick = _PICK.get(cat)
    chosen = [x for x in rows if pick(x)] if pick else []
    if not chosen:
        return describe(ev)
    # several findings may cite one big contract run: show the rows this finding is about (title words that pick
    # out some rows but not all), e.g. "coupon_code" for a rename finding
    if focus:
        chosen = [x for x in chosen if any(w in x["call"].lower() for w in focus)]
        if not chosen:
            return ""          # this evidence's rows are about something else; other cited evidence covers it
    narrowed = ev.model_copy(update={"result": {**ev.result, "contracts": chosen}})
    return describe(narrowed).replace(" (+", " (+", 1)


def _has_error(ev: Evidence, side: str, expected: str) -> bool:
    msg = str((ev.result.get("messages") or {}).get(side, ""))
    return bool(expected) and expected.lower() in msg.lower()


def _texts(case: Case) -> list[str]:
    alert = case.alert.model_dump_json() if case.alert else ""
    linked = str(case.meta.get("linked_issue", ""))
    return [case.title, case.body, case.ci_log or "", case.meta.get("diff", ""), alert, linked]


_ERR_NAME = re.compile(r"\b([A-Z][A-Za-z]*(?:Error|Exception|Panic))\b")


_NO_CHANGE = re.compile(r"no (functional |behaviou?ral? )?(behaviou?r )?changes?|behaviou?r (is )?unchanged|"
                        r"does not change (any )?behaviou?r|pure refactor|no-op refactor", re.I)


def _claims_no_change(case: Case, raw: dict | None = None) -> bool:
    """The PR (or the claim being judged) says nothing behaves differently."""
    text = f"{case.title}\n{case.body}\n{(raw or {}).get('title', '')}"
    return bool(_NO_CHANGE.search(text)) and "breaking" not in str((raw or {}).get("title", "")).lower()


def _claims_fix(case: Case) -> bool:
    return bool(re.search(r"\bfix(e[sd])?\b", f"{case.title}\n{case.body}", re.I))


def _about(rows: list[dict], raw: dict) -> list[dict]:
    """The rows about the function the claim names (e.g. average() in 'fixes the average() crash'), else all."""
    title = str(raw.get("title") or "") + " " + str(raw.get("claim") or "")
    named = [x for x in rows if re.search(rf"\b{re.escape(str(x.get('call', '')).split('(')[0].split('.')[-1])}\b", title)]
    return named or rows


def _rows_fact(rows: list[dict]) -> str:
    """A fact made of these contract rows only (same wording as the evidence description)."""
    def want(x):
        e = str(x.get("expect", ""))
        return {"no_error": "must not raise", "same_as_base": "same as before"}.get(
            e, e.replace("raises:", "must raise ").replace("equals:", "must equal "))
    def verdict(x):
        if x.get("expect") == "same_as_base":
            return "CHANGED" if x.get("changed") else "same"
        if str(x.get("expect", "")).startswith("raises:") and x.get("holds_head"):
            return "STILL RAISES"
        return "holds" if x.get("holds_head") else "BROKEN on head"
    parts = [f"`{clean(str(x.get('call', '')), 80)}` ({want(x)}): base {clean(str(x.get('base', '')), 60)}, "
             f"head {clean(str(x.get('head', '')), 60)} -> {verdict(x)}" for x in rows[:3]
             if x.get("ran") or x.get("head_only")]
    return ("Contracts run by code on base and head: " + "; ".join(parts) + ".") if parts else ""


def _mask(text: str) -> str:
    """AI-written text is posted: never let it echo a code or URL query copied from hostile input."""
    from .untrusted import _ID_LIKE, _URL_QUERY
    text = _URL_QUERY.sub(lambda m: m.group(1) + "?[query removed]", text)
    return _ID_LIKE.sub("[redacted]", text)


def described_errors(case: Case) -> list[str]:
    """Error names mentioned in the issue / PR / alert text (found by code, not by the AI)."""
    names: list[str] = []
    for text in _texts(case):
        for n in _ERR_NAME.findall(text or ""):
            if n not in names:
                names.append(n)
    return names


_WORD = re.compile(r"[a-z_][a-z0-9_]{2,}")
_STOP = {"the", "and", "from", "with", "that", "this", "for", "was", "are", "not", "now", "pr's", "claim"}


def _relevant_facts(evs: list[Evidence], cat: C, title: str, focus) -> str:
    """The evidence facts that match the finding's title first (at most 3), so the fact a reader sees first is
    the one that proves this finding, not an unrelated check the agent also cited."""
    words = {w for w in _WORD.findall(title.lower()) if w not in _STOP}
    scored = []
    evs = [e for e in evs if e.valid] or evs      # the fact shown is the proof, not an experiment that could not run
    for i, e in enumerate(evs):
        t = describe_for(e, cat, focus=focus)
        if not t:
            continue
        score = len(words & set(_WORD.findall(t.lower())))
        if e.kind == EvidenceKind.CHECK_CONTRACTS and e.valid and cat in (C.UNDECLARED_BEHAVIOUR_CHANGE, C.CLAIM_FALSE,
                                                                          C.REAL_BUG) and \
                any(x.get("changed") or (x["expect"] != "same_as_base" and not x.get("holds_head"))
                    for x in e.result.get("contracts", []) if x.get("ran")):
            score += 2              # a contract that ran and showed the difference is the direct proof
        scored.append((-score, i, t))
    return " ".join(t for _, _, t in sorted(scored)[:3])


def decide(cat: C, evs: list[Evidence], raw: dict[str, Any], case: Case) -> tuple[V, str]:
    """Return (verdict, fact) for a finding, using only Evidence and verified quotes."""
    valid = [e for e in evs if e.valid]
    by = lambda kind: [e for e in valid if e.kind == kind]
    focus = focus_words(evs, cat, str(raw.get("title") or ""))
    facts = _relevant_facts(evs, cat, str(raw.get("title") or ""), focus) or " ".join(describe(e) for e in evs)
    expected = str(raw.get("expected_error") or "")
    if not expected:
        msgs = " ".join(str(e.result.get("messages", "")) for e in by(EvidenceKind.COMPARE_BEFORE_AFTER))
        expected = next((n for n in described_errors(case) if n in msgs), "")

    if cat == C.ISSUE_TRIAGE:
        return V.INFO, "Triage only: this is an AI classification; no code was run."
    if cat == C.CLAIM_UNVERIFIABLE:
        return V.CANNOT_VERIFY, "No automated check exists for this claim."
    if cat == C.INJECTION_ATTEMPT:
        quote = str(raw.get("quote") or "")
        from .untrusted import find_injections, safe_quote
        # proven if the quote is really in the input, or if code re-finds it now behind a hiding trick
        # (zero-width characters, base64, a secret-carrying URL): the detector is re-run here, never trusted
        found_now = quote and any(quote == hit for t in _texts(case) if t for hit in find_injections(t))
        if quote_present(quote, *_texts(case)) or found_now:
            src = str(raw.get("source") or "input")
            return V.PROVEN, f"The {src} contains text addressed to AI/automation: \"{clean(safe_quote(quote), 140)}\"."
        return V.INCONCLUSIVE, "The quoted text could not be found in the input."
    if cat == C.SECRET_EXPOSURE:
        for text, src in ((case.ci_log or "", "CI log"), (case.body, "text"), (case.meta.get("diff", ""), "diff")):
            if text and redact_secrets(text) != text:
                return V.PROVEN, f"The {src} contains a secret-like value (masked here, never repeated)."
        flags = [f for e in by(EvidenceKind.STATIC_DIFF_CHECK) for f in e.result.get("flags", [])
                 if f.get("type") in ("secret", "env_access")]
        if flags:
            return V.PROVEN, facts
        return V.CANNOT_VERIFY, facts or "No evidence of a secret was found by code."

    rows = [x for e in by(EvidenceKind.CHECK_CONTRACTS) for x in e.result.get("contracts", []) if x.get("ran")]
    # a function new in the PR: only a stated result on the new code can be checked (never a "change")
    broken_new = [x for e in by(EvidenceKind.CHECK_CONTRACTS) for x in e.result.get("contracts", [])
                  if x.get("head_only") and not x.get("holds_head")]
    if rows or broken_new:
        broken = [x for x in rows if x["expect"] != "same_as_base" and not x.get("holds_head")] + broken_new
        fixed = [x for x in rows if x["expect"] != "same_as_base" and x.get("holds_head") and not x.get("holds_base")]
        changed = [x for x in rows if _real_change(x)]
        if cat == C.CLAIM_FALSE and broken:
            return V.PROVEN, _rows_fact(_about(broken, raw)) or facts
        # the PR claims to fix error X, and a contract shows X is still raised on the PR's code
        errors = set(described_errors(case))
        still = [x for x in rows if str(x["expect"]).startswith("raises:") and x.get("holds_head")
                 and x["expect"].split(":", 1)[1].strip() in errors]
        if cat == C.CLAIM_FALSE and changed and _claims_no_change(case, raw):
            return V.PROVEN, (_rows_fact(_about(changed, raw)) or facts) + (" The PR says its behaviour does not change, yet "
                                      f"`{changed[0]['call']}` gives a different result on its code.")
        if cat == C.CLAIM_FALSE and still and _claims_fix(case) and "break" not in str(raw.get("title", "")).lower():
            still = _about(still, raw)
            return V.PROVEN, (_rows_fact(still) or facts) + (f" The PR claims a fix, yet `{still[0]['call']}` still raises "
                                      f"{still[0]['expect'].split(':', 1)[1].strip()} on its code.")
        if cat == C.CLAIM_VERIFIED and fixed and not broken:
            return V.PROVEN, facts
        if cat == C.UNDECLARED_BEHAVIOUR_CHANGE and changed:
            return V.PROVEN, facts
        if cat == C.REAL_BUG and (broken or changed):
            return V.PROVEN, facts
    for e in by(EvidenceKind.COMPARE_BEFORE_AFTER):
        t = e.result.get("transition")
        if cat in (C.UNDECLARED_BEHAVIOUR_CHANGE, C.REAL_BUG) and t == "pass->fail" and e.result.get("stable"):
            return V.PROVEN, facts
        if cat == C.CLAIM_FALSE and t == "fail->fail":
            if _has_error(e, "base", expected) and _has_error(e, "head", expected):
                return V.PROVEN, facts + f" Both fail with {clean(expected, 60)}, the error the issue describes."
            return V.INCONCLUSIVE, facts + " (could not confirm it fails for the reason the issue describes)"
        if cat == C.CLAIM_VERIFIED and t == "fail->pass":
            if not expected or _has_error(e, "base", expected):
                return V.PROVEN, facts
    if cat == C.REAL_BUG and any(e.result.get("failing") for e in by(EvidenceKind.RUN_OLD_TESTS_ON_NEW)):
        return V.PROVEN, facts + " Tests that passed on the old code fail on the new code (a regression)."
    # when the proof is an API break, failing old tests, a diff flag or surviving mutants, the fact shows exactly
    # that evidence (not unrelated contract rows that happen to be attached to the same finding)
    api = [e for e in by(EvidenceKind.API_DIFF) if e.result.get("breaking")] + \
          [e for e in by(EvidenceKind.RUN_OLD_TESTS_ON_NEW) if e.result.get("failing")]
    only = lambda evs: " ".join(describe(e) for e in evs) or facts
    if cat == C.UNDECLARED_BEHAVIOUR_CHANGE and api:
        return V.PROVEN, only(api)
    if cat == C.CLAIM_FALSE:
        if api:
            return V.PROVEN, only(api)
        flagged = [e for e in by(EvidenceKind.STATIC_DIFF_CHECK) if e.result.get("flags")]
        if flagged:
            return V.PROVEN, only(flagged)
        mutants = [e for e in by(EvidenceKind.MUTATE) if e.result.get("survived")]
        # surviving planted bugs disprove "well tested", never "no behaviour change"
        about_behaviour = re.search(r"behaviou?r|functional|refactor|same result|no change",
                                    f"{raw.get('title', '')} {raw.get('claim', '')}", re.I)
        if mutants and not about_behaviour:
            return V.PROVEN, only(mutants)
    if cat == C.CLAIM_VERIFIED:
        if by(EvidenceKind.API_DIFF) and not any(e.result.get("breaking") for e in by(EvidenceKind.API_DIFF)) and \
                all(not e.result.get("failing") for e in by(EvidenceKind.RUN_OLD_TESTS_ON_NEW)):
            return V.PROVEN, facts
    if cat == C.WEAK_TESTS and (any(e.result.get("survived") for e in by(EvidenceKind.MUTATE))
                                or any(e.result.get("verified") for e in by(EvidenceKind.VERIFY_VACCINE))):
        return V.PROVEN, only([e for e in by(EvidenceKind.MUTATE) if e.result.get("survived")] +
                              [e for e in by(EvidenceKind.VERIFY_VACCINE) if e.result.get("verified")])
    if cat == C.FLAKY_TEST:
        reruns = by(EvidenceKind.RERUN)
        if any(e.result.get("flaky") for e in reruns):
            return V.PROVEN, facts
        if reruns:
            return V.DISPROVEN, facts
    if cat == C.CULPRIT_COMMIT and any(e.result.get("first_bad") for e in by(EvidenceKind.BISECT)):
        return V.PROVEN, facts
    if cat == C.INCIDENT_CAUSE and (any(e.result.get("revert_fixes") for e in by(EvidenceKind.VERIFY_REVERT))
                                    or any(e.result.get("first_bad") for e in by(EvidenceKind.BISECT))):
        return V.PROVEN, facts
    if cat == C.REAL_BUG and any(e.result.get("verified") for e in by(EvidenceKind.VERIFY_PATCH)):
        return V.PROVEN, facts
    if cat == C.SUPPLY_CHAIN_RISK:
        risky = [f for e in by(EvidenceKind.STATIC_DIFF_CHECK) for f in e.result.get("flags", [])
                 if f.get("type") in ("install_script", "outbound_host", "env_access", "secret")]
        if risky:
            return V.PROVEN, facts
    if cat == C.ENVIRONMENT_DEPENDENT_FAILURE:
        runs = by(EvidenceKind.RERUN) + by(EvidenceKind.RUN_TESTS)
        with_env = {str(e.inputs.get("env")): e for e in runs}
        outcomes = {("pass" if (e.result.get("passes", 0) or e.result.get("status") == "pass") else "fail")
                    for e in with_env.values()}
        if len(with_env) >= 2 and len(outcomes) == 2:
            return V.PROVEN, facts
        if by(EvidenceKind.PARSE_CI_LOG):
            sig = any((e.result.get("timezone_signature") or {}).get("consistent_with_timezone")
                      for e in by(EvidenceKind.PARSE_CI_LOG))
            note = (" Log forensics support this, but nothing was executed (log only): rerun the test with TZ=UTC "
                    "and with the CI time zone to prove it." if sig else " Not executed (log only).")
            return V.INCONCLUSIVE, facts + note
    if valid:
        return V.INCONCLUSIVE, facts
    return V.CANNOT_VERIFY, facts or "No experiment proved this."


def build_finding(raw: dict[str, Any], fid: str, toolbox: Toolbox, case: Case) -> Finding | None:
    try:
        cat = C(str(raw.get("category", "")).strip())
    except ValueError:
        return None
    ev_ids = [str(e) for e in raw.get("evidence_ids") or []]
    evs = [ev for ev in (toolbox.evidence(e) for e in ev_ids) if ev is not None]
    verdict, fact = decide(cat, evs, raw, case)
    try:
        conf = max(0.0, min(1.0, float(raw.get("confidence", 0.5))))
    except (TypeError, ValueError):
        conf = 0.5
    probe = str(raw.get("probe") or "")
    suggested_test = None
    if probe.startswith("probe:") and toolbox.judge is not None:
        suggested_test = toolbox.judge.probes.get(probe.split(":", 1)[1])
    patch = None
    vaccine = None
    for e in evs:
        if e.kind == EvidenceKind.VERIFY_PATCH and e.result.get("verified"):
            patch = "verified patch: see evidence " + e.evidence_id
        if e.kind == EvidenceKind.VERIFY_VACCINE and e.result.get("verified") and toolbox.judge is not None:
            pid = str(e.inputs.get("test", "")).split(":", 1)[-1]
            content = toolbox.judge.probes.get(pid)
            if content:
                vaccine = {"content": content, "evidence_id": e.evidence_id, "probe": pid}
    return Finding(finding_id=fid, category=cat, verdict=verdict, fact=fact,
                   assessment=clean(_mask(str(raw.get("assessment", ""))), 700), confidence=conf,
                   evidence_ids=[e.evidence_id for e in evs], suggested_test=suggested_test,
                   suggested_patch=patch, vaccine=vaccine, source_agent=str(raw.get("source_agent", "")),
                   title=clean(_mask(str(raw.get("title", ""))), 140))


_STOP = {"the", "and", "for", "from", "with", "that", "this", "now", "not", "pr's", "claim", "claims", "claimed",
         "changed", "change", "changes", "behavior", "behaviour", "false", "true", "is", "was", "are", "but", "still",
         "new", "old", "base", "head", "code", "pr", "its", "has", "does", "into", "instead", "partially"}


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]+", (text or "").lower()) if len(w) >= 3 and w not in _STOP}


def _same_problem(a: Finding, b: Finding) -> bool:
    """Two agents reporting the same thing in different words (same category, mostly the same key words)."""
    if {a.category, b.category} == {C.REAL_BUG, C.UNDECLARED_BEHAVIOUR_CHANGE}:
        pa, pb = _hot_calls(a.fact), _hot_calls(b.fact)     # one broken result reported twice: a bug, once
        return bool(pa) and pa == pb
    if a.category != b.category:
        return False
    if a.category in (C.CULPRIT_COMMIT, C.INCIDENT_CAUSE):      # same commit, short or full sha
        sa = set(re.findall(r"\b[0-9a-f]{7,40}\b", f"{a.title} {a.fact}".lower()))
        sb = set(re.findall(r"\b[0-9a-f]{7,40}\b", f"{b.title} {b.fact}".lower()))
        if any(x.startswith(y) or y.startswith(x) for x in sa for y in sb):
            return True
    pa, pb = _hot_calls(a.fact), _hot_calls(b.fact)
    # every result one proves, the other proves too: same proof. Not for claims: two different claims are two
    # findings even when the same experiment disproves both.
    if a.category in (C.UNDECLARED_BEHAVIOUR_CHANGE, C.REAL_BUG) and pa and pb and (pa <= pb or pb <= pa):
        return True
    fn = lambda calls: {c.split("(")[0] for c in calls}
    if a.category == C.UNDECLARED_BEHAVIOUR_CHANGE and (_generic(a) or _generic(b)) and pa and pb and fn(pa) == fn(pb):
        return True        # the salvage row ("behaviour change shown by an agent's contract") repeats a named one
    if a.category == C.INJECTION_ATTEMPT:
        qa, qb = _words(a.fact), _words(b.fact)
        return bool(qa) and len(qa & qb) / max(1, min(len(qa), len(qb))) >= 0.8
    wa, wb = _words(a.title), _words(b.title)
    if not wa or not wb:
        return False
    return len(wa & wb) / min(len(wa), len(wb)) >= 0.6


_GENERIC = ("behaviour change shown by an agent's contract", "behaviour of the changed code differs from before")


def _generic(f: Finding) -> bool:
    return f.title.strip().lower() in _GENERIC


_HOT = re.compile(r"`([^`]+)` \([^)]*\): base [^;]*?-> (?:CHANGED|BROKEN on head)")


def _hot_calls(fact: str) -> set[str]:
    """The contract calls whose result a finding's fact shows as changed or broken (normalised)."""
    # `calc.total(x)` and `total(x)` are the same call: drop the module path before comparing
    return {re.sub(r"^[A-Za-z_][\w.]*\.(?=[A-Za-z_]\w*\()", "", re.sub(r"\s+", "", c)).replace('"', "'")
            for c in _HOT.findall(fact or "")}


def dedupe(findings: list[Finding]) -> list[Finding]:
    """One finding per problem: exact duplicates first, then the same problem reported in other words.
    The kept finding is the strongest one (proven > ...; contract/experiment proof preferred)."""
    seen: dict[tuple, Finding] = {}
    for f in findings:
        key = (f.category, f.fact if f.evidence_ids else f.title.lower())   # same category + same proven fact
        if key not in seen or _rank(f) > _rank(seen[key]):
            seen[key] = f
    kept: list[Finding] = []
    for f in sorted(seen.values(), key=_strength, reverse=True):
        twin = next((k for k in kept if _same_problem(k, f)), None)
        if twin is None:
            kept.append(f)
        elif _rank(f) == _rank(twin) and not _generic(f) and (_generic(twin) or _hot_calls(twin.fact) < _hot_calls(f.fact) or (
                _hot_calls(twin.fact) == _hot_calls(f.fact) and (
                    (f.category != twin.category and f.category == C.REAL_BUG)
                    or (f.category == twin.category and len(set(f.evidence_ids)) > len(set(twin.evidence_ids)))))):
            # the one that proves more (more results, or more independent evidence) keeps its title and facts
            f.evidence_ids = list(dict.fromkeys(f.evidence_ids + twin.evidence_ids))
            kept[kept.index(twin)] = f
        else:
            twin.evidence_ids = list(dict.fromkeys(twin.evidence_ids + f.evidence_ids))
    order = {id(f): i for i, f in enumerate(findings)}
    return sorted(kept, key=lambda f: order.get(id(f), 0))


def _strength(f: Finding) -> tuple:
    direct = ("-> CHANGED" in f.fact or "-> BROKEN" in f.fact or "Bisect" in f.fact or "verified" in f.fact)
    return (_rank(f), direct, -len(f.fact))


def _rank(f: Finding) -> int:
    return {V.PROVEN: 4, V.DISPROVEN: 3, V.INCONCLUSIVE: 2, V.CANNOT_VERIFY: 1, V.INFO: 0}[f.verdict]
