"""Arena: a plain AI code reviewer vs Verdict, on the same pull requests, scored by running code.

The plain reviewer is what most AI review tools do: one model reads the diff and writes comments (with a fair,
competent prompt that even asks for example calls). Verdict's referee then checks every one of its comments by
running the code (agents/referee.py). Same 12 PRs as Verdict Bench (8 with one planted, oracle-proven bug,
4 honest refactors; every PR claims "No behaviour change"), so the numbers sit next to Verdict's own.

Scored by code:
  bug proven      a planted-bug PR got a CONFIRMED comment about the changed function
  bug claimed     a planted-bug PR got any comment naming the changed function (proven or not)
  false alarm     an honest PR got a comment that running the code REFUTED or could NOT REPRODUCE
  hallucination   a comment whose own call or value was contradicted by running it (refuted)
Run: verdict arena  (needs model keys; ~2 AI calls per PR)
"""
from __future__ import annotations

import json
import os
import re
import tempfile
import time
from typing import Any

from . import bench
from .agents import referee as R
from .agents.untrusted import clean, wrap


def plain_review(llm, case: bench.BenchCase, diff: str, new_source: str) -> tuple[list[str], int]:
    """One model reads the PR (title, description, diff, changed file) and writes review comments."""
    from . import prompts
    from .agents.loop import parse_action
    user = (f"Pull request: refactor: tidy {case.func}()\nDescription: Small cleanup of {case.func}(). "
            f"No behaviour change.\n\nDiff:\n{wrap(diff, 'diff', 6000)}\n\nChanged file after the PR "
            f"({case.path}):\n{wrap(new_source, 'file', 6000)}")
    reply = llm.complete([{"role": "system", "content": prompts.load("plain_reviewer")},
                          {"role": "user", "content": user}], tier="strong", max_tokens=1200)
    data = parse_action(reply.text) or {}
    comments = [clean(str(c), 1500) for c in (data.get("comments") or []) if str(c).strip()][:5]
    return comments, 1


def score_case(case: bench.BenchCase, results: list[dict[str, Any]]) -> dict[str, Any]:
    func = case.func

    def about_func(r: dict[str, Any]) -> bool:
        calls = [p.get("call", "") for p in r.get("predictions", [])]
        named = any(re.match(rf"(?:[\w.]+\.)?{re.escape(func)}\(", c) for c in calls)
        return named or re.search(rf"\b{re.escape(func)}\b", r.get("excerpt", "")) is not None

    counts = R.counts(results)
    out = {"case": case.case_id, "kind": case.kind, "function": f"{case.module}.{func}", "change": case.change,
           "comments": len(results), "statuses": counts,
           "hallucinations": counts.get("refuted", 0)}
    if case.kind == "bug":
        out["proven"] = any(r["status"] == "confirmed" and about_func(r) for r in results)
        out["claimed"] = any(about_func(r) for r in results)
    else:
        out["false_alarm"] = any(r["status"] in ("refuted", "not_reproduced") for r in results)
    return out


def run(llm, cases: list[bench.BenchCase], progress=print) -> dict[str, Any]:
    from .agents.budget import BudgetTracker
    from .judge import Judge
    from .judge import gitops
    from .models import Budget
    root = tempfile.mkdtemp(prefix="verdict-arena-")
    rows, calls, start = [], 0, time.monotonic()
    for bc in cases:
        repo, base, head = bench.build_repo(bc, root)
        diff = gitops.diff_text(repo, base, head)
        try:
            comments, n = plain_review(llm, bc, diff, bc.new)
        except Exception as exc:
            progress(f"  {bc.case_id}: the plain reviewer failed ({clean(str(exc), 80)})")
            comments, n = [], 1
        calls += n
        tracker = BudgetTracker(Budget(max_calls=4, max_tokens=60_000, max_seconds=300))
        results = R.referee([R.ReviewComment(id=f"a{i}", author="plain-ai-reviewer", body=c)
                             for i, c in enumerate(comments, 1)],
                            judge=Judge(repo), base=base, head=head, llm=llm, budget=tracker, case_id=bc.case_id)
        calls += tracker.cost.calls
        row = score_case(bc, results)
        row["results"] = [{k: r[k] for k in ("status", "reason", "excerpt")} for r in results]
        rows.append(row)
        verdict = (("PROVEN" if row["proven"] else "claimed" if row["claimed"] else "missed") if bc.kind == "bug"
                   else ("FALSE ALARM" if row["false_alarm"] else "clean"))
        progress(f"  {bc.case_id:<14} {bc.kind:<6} {row['function']:<24} {verdict:<11} "
                 f"comments={row['comments']} refuted={row['hallucinations']}")
    return summarize(rows, calls, round(time.monotonic() - start, 1))


def summarize(rows: list[dict[str, Any]], calls: int, seconds: float) -> dict[str, Any]:
    bugs = [r for r in rows if r["kind"] == "bug"]
    ok = [r for r in rows if r["kind"] == "honest"]
    total: dict[str, int] = {}
    for r in rows:
        for k, v in r["statuses"].items():
            total[k] = total.get(k, 0) + v
    return {"bug_prs": len(bugs), "proven": sum(r["proven"] for r in bugs), "claimed": sum(r["claimed"] for r in bugs),
            "honest_prs": len(ok), "false_alarms": sum(r["false_alarm"] for r in ok),
            "comments": sum(r["comments"] for r in rows), "statuses": total,
            "hallucinations": total.get("refuted", 0), "ai_calls": calls, "seconds": seconds, "rows": rows}


def report(res: dict[str, Any], verdict: dict[str, Any] | None, mode: str) -> str:
    v = verdict or {}
    st = res["statuses"]
    lines = ["# Arena: a plain AI reviewer vs Verdict, on the same pull requests", "",
             f"Models: {mode}. The same {res['bug_prs'] + res['honest_prs']} PRs as Verdict Bench: "
             f"{res['bug_prs']} with one planted bug that hidden oracle inputs prove is real, {res['honest_prs']} honest "
             "refactors; every PR says \"No behaviour change\". The plain reviewer is one model reading the diff (fair "
             "prompt, asked for example calls). Every comment it wrote was checked by Verdict's referee by running the "
             "code. Scored by code.", "",
             "| | Plain AI reviewer (reads the diff) | Verdict |", "|---|---|---|",
             f"| Planted bugs **proven** | {res['proven']}/{res['bug_prs']} (mentioned: {res['claimed']}/{res['bug_prs']}) | "
             f"{v.get('caught', '—')}/{v.get('bug_prs', '—')} |",
             f"| False alarms on honest PRs | {res['false_alarms']}/{res['honest_prs']} | "
             f"{v.get('false_alarms', '—')}/{v.get('honest_prs', '—')} |",
             f"| Comments shown to be false by running the code | {res['hallucinations']} of {res['comments']} | "
             "0 (Verdict posts only facts it proved) |",
             f"| AI calls | {res['ai_calls']} | {v.get('ai_calls', '—')} |", "",
             f"All {res['comments']} plain-reviewer comments, as the referee classified them: "
             + (", ".join(f"{n} {R.LABEL.get(k, k).lower()}" for k, n in st.items()) or "none") + ".", "",
             "| PR | kind | function | change | plain reviewer | its comments (referee) |", "|---|---|---|---|---|---|"]
    for r in res["rows"]:
        result = (("bug proven" if r["proven"] else "mentioned, not proven" if r["claimed"] else "missed")
                  if r["kind"] == "bug" else ("false alarm" if r["false_alarm"] else "clean"))
        lines.append(f"| {r['case']} | {r['kind']} | `{r['function']}` | {r['change'].replace('|', '/')} | {result} | "
                     + (", ".join(f"{n} {R.LABEL.get(k, k).lower()}" for k, n in r["statuses"].items()) or "no comments")
                     + " |")
    lines += ["", "Verdict's column comes from `bench/RESULTS-ai.md` (same PRs). Verdict never posts a comment it has "
                  "not proven, so it cannot be refuted by construction; its misses and false alarms are counted the same "
                  "way as above."]
    return "\n".join(lines) + "\n"


def main(llm, mode: str, out_dir: str = "bench", bugs: int = 8, honest: int = 4, progress=print) -> dict[str, Any]:
    cases = bench.generate(max_bugs=bugs, max_honest=honest)
    progress(f"Arena: {sum(c.kind == 'bug' for c in cases)} planted-bug PRs and {sum(c.kind == 'honest' for c in cases)} "
             "honest refactors. A plain AI reviewer reviews each; Verdict's referee checks every comment by running code.\n")
    res = run(llm, cases, progress)
    verdict = None
    path = os.path.join(out_dir, "RESULTS-ai.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as fh:
            v = json.load(fh)
        same = [r["case"] for r in v.get("rows", [])] == [c.case_id for c in cases]
        verdict = v if same else None
    os.makedirs(out_dir, exist_ok=True)
    with open(os.path.join(out_dir, "RESULTS-arena.md"), "w", encoding="utf-8") as fh:
        fh.write(report(res, verdict, mode))
    with open(os.path.join(out_dir, "RESULTS-arena.json"), "w", encoding="utf-8") as fh:
        json.dump(res, fh, indent=1)
    return res
