"""Verdict Bench: measured accuracy on pull requests whose truth is known.

Code builds the benchmark (no AI): a small shop project with tests, then
  - BUG PRs: one real behaviour change planted in one function (operator, boundary, constant or a removed guard),
    described as "refactor ... No behaviour change." Each planted change is kept only if hidden oracle inputs
    (never shown to Verdict) prove the old and new code really behave differently.
  - HONEST PRs: behaviour-preserving refactors (docstring, local rename, extracted result), same description.
    Kept only if the oracle inputs give identical results.
Verdict then reviews every PR like a real one. Scoring is code:
  detected      = a BUG PR got a PROVEN undeclared_behaviour_change / claim_false / real_bug finding
  false alarm   = an HONEST PR got such a PROVEN finding
Run:  verdict bench --no-ai          (code only, no keys, ~1 minute)
      verdict bench --cases 10       (with your models; ~15-20 AI calls per PR)
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any

SEED = {
    "shop/pricing.py": '''def total(prices, coupon=None):
    value = sum(prices)
    if coupon == "TEN" and value >= 50:
        value = value * 0.9
    return round(value, 2)


def average(xs):
    if not xs:
        return 0.0
    return sum(xs) / len(xs)


def shipping(weight_kg):
    if weight_kg <= 0:
        raise ValueError("weight must be positive")
    if weight_kg < 1:
        return 4.99
    return round(4.99 + (weight_kg - 1) * 1.5, 2)


def tax(amount, rate=0.2):
    return round(amount * rate, 2)


def clamp_quantity(q, max_q=10):
    if q < 1:
        return 1
    if q > max_q:
        return max_q
    return q
''',
    "shop/text.py": '''def slugify(title):
    words = "".join(c if c.isalnum() else " " for c in title.lower()).split()
    return "-".join(words)


def truncate(text, limit=10):
    if len(text) <= limit:
        return text
    return text[: limit - 3] + "..."


def initials(name):
    parts = [p for p in name.split() if p]
    return "".join(p[0].upper() for p in parts)
''',
    "shop/__init__.py": "",
    "tests/test_shop.py": '''from shop.pricing import average, clamp_quantity, shipping, tax, total
from shop.text import initials, slugify, truncate


def test_total():
    assert total([10, 20]) == 30


def test_average():
    assert average([2, 4]) == 3


def test_shipping():
    assert shipping(2) == 6.49


def test_tax():
    assert tax(100) == 20


def test_clamp():
    assert clamp_quantity(5) == 5


def test_slugify():
    assert slugify("Hello World") == "hello-world"


def test_truncate():
    assert truncate("short") == "short"


def test_initials():
    assert initials("ada lovelace") == "AL"
''',
    "pyproject.toml": "[tool.pytest.ini_options]\npythonpath=['.']\n",
}

# Hidden oracle inputs per function (code only; never given to Verdict): they decide what is truly changed.
ORACLE = {
    ("shop.pricing", "total"): ["[10, 20]", "[50], 'TEN'", "[49.99], 'TEN'", "[60], 'TEN'", "[1.005]", "[]",
                                "[1.006]", "[100], None", "[25, 25], 'TEN'"],
    ("shop.pricing", "average"): ["[]", "[2, 4]", "[1]", "[1, 2]", "[0.1, 0.2, 0.3]"],
    ("shop.pricing", "shipping"): ["0", "-1", "0.5", "1", "2", "3.5", "10"],
    ("shop.pricing", "tax"): ["100", "0", "19.99", "100, 0.1", "1.005"],
    ("shop.pricing", "clamp_quantity"): ["0", "1", "5", "10", "11", "-3", "3, 2"],
    ("shop.text", "slugify"): ["'Hello World'", "'  A  b '", "'x'", "''", "'Hello, World!'"],
    ("shop.text", "truncate"): ["'short'", "'exactly10!'", "'this is long text'", "'abcdefghijk', 5", "''"],
    ("shop.text", "initials"): ["'ada lovelace'", "'x'", "''", "'a b c'", "'  grace   hopper '"],
}
BUG_CATEGORIES = {"undeclared_behaviour_change", "claim_false", "real_bug"}
MAX_BUGS_PER_FUNC = 3


@dataclass
class BenchCase:
    case_id: str
    kind: str                 # "bug" | "honest"
    module: str
    func: str
    change: str
    path: str
    old: str
    new: str
    oracle_diffs: list[str] = field(default_factory=list)


def _git(repo: str, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "bench", "GIT_AUTHOR_EMAIL": "bench@localhost",
           "GIT_COMMITTER_NAME": "bench", "GIT_COMMITTER_EMAIL": "bench@localhost"}
    return subprocess.run(["git", "-C", repo, *args], capture_output=True, text=True, env=env, check=True).stdout.strip()


def _func_lines(source: str, func: str) -> list[int]:
    import ast
    for node in ast.parse(source).body:
        if isinstance(node, ast.FunctionDef) and node.name == func:
            return list(range(node.lineno + 1, node.end_lineno + 1))
    return []


def _oracle(files: dict[str, str], module: str, func: str) -> list[str]:
    """Results of the oracle inputs, computed in a separate Python process (literal repr per input)."""
    with tempfile.TemporaryDirectory() as d:
        for rel, text in files.items():
            p = os.path.join(d, rel)
            os.makedirs(os.path.dirname(p), exist_ok=True)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
        code = ("import json, importlib\nm = importlib.import_module(%r)\nout = []\n"
                "for a in %r:\n    try:\n        out.append('ok ' + repr(eval('m.%s(' + a + ')')))\n"
                "    except Exception as e:\n        out.append('raised ' + type(e).__name__)\n"
                "print(json.dumps(out))\n") % (module, ORACLE[(module, func)], func)
        r = subprocess.run([sys.executable, "-c", code], cwd=d, capture_output=True, text=True, timeout=30)
        return json.loads(r.stdout.strip().splitlines()[-1]) if r.returncode == 0 and r.stdout.strip() else []


def _bug_variants(source: str, rel: str, func: str) -> list[tuple[str, str]]:
    """(label, new source): operator / constant mutants from the Python adapter plus a removed-guard variant."""
    from .judge.adapters.python import PythonAdapter
    out = []
    lines = _func_lines(source, func)
    src_lines = source.splitlines(keepends=True)
    for m in PythonAdapter().mutants(source, rel, lines, limit=12):
        line = src_lines[m.line - 1]
        new_line = line[:m.col_start] + m.replacement + line[m.col_end:]
        new = "".join(src_lines[:m.line - 1] + [new_line] + src_lines[m.line:])
        out.append((m.label(), new))
    for i, ln in enumerate(lines):                 # remove a guard: "if ...:\n    return/raise ..." pair
        text = src_lines[ln - 1]
        nxt = src_lines[ln] if ln < len(src_lines) else ""
        if text.strip().startswith("if ") and nxt.strip().startswith(("return", "raise")):
            new = "".join(src_lines[:ln - 1] + src_lines[ln + 1:])
            out.append((f"{rel}:{ln} guard `{text.strip()}` removed", new))
    return out


def _honest_variants(source: str, func: str) -> list[tuple[str, str]]:
    out = []
    m = re.search(rf"(def {func}\([^)]*\):\n)", source)
    if m:
        out.append(("docstring added", source.replace(m.group(1), m.group(1) + f'    """{func.replace("_", " ").capitalize()}."""\n', 1)))
    lines = _func_lines(source, func)
    body = "".join(source.splitlines(keepends=True)[lines[0] - 1:lines[-1]]) if lines else ""
    local = re.search(r"^\s+([a-z_][a-z0-9_]*) = ", body, re.M)
    if local and local.group(1) not in ("value_", ):
        name = local.group(1)
        new_body = re.sub(rf"\b{name}\b", f"{name}_", body)
        out.append((f"local `{name}` renamed", source.replace(body, new_body, 1)))
    last = re.search(r"^(\s+)return (.+)$", body.splitlines()[-1] if body else "", re.M)
    if last:
        ind, expr = last.group(1), last.group(2)
        new_body = body.rsplit(f"{ind}return {expr}", 1)[0] + f"{ind}result = {expr}\n{ind}return result\n"
        out.append(("return value extracted", source.replace(body, new_body, 1)))
    return out


def generate(max_bugs: int = 20, max_honest: int = 10) -> list[BenchCase]:
    """Planted-bug and honest refactor PRs, each checked against the hidden oracle."""
    bugs: list[BenchCase] = []
    honest: list[BenchCase] = []
    for (module, func) in ORACLE:
        rel = module.replace(".", "/") + ".py"
        old = SEED[rel]
        before = _oracle(SEED, module, func)
        kept = 0
        for label, new in _bug_variants(old, rel, func):
            after = _oracle({**SEED, rel: new}, module, func)
            diffs = [f"{func}({a}): {b} -> {h}" for a, b, h in zip(ORACLE[(module, func)], before, after) if b != h]
            if after and diffs and kept < MAX_BUGS_PER_FUNC:
                bugs.append(BenchCase(f"bench-bug-{len(bugs) + 1:02d}", "bug", module, func, label, rel, old, new, diffs))
                kept += 1
        for label, new in _honest_variants(old, func):
            after = _oracle({**SEED, rel: new}, module, func)
            if after and after == before:
                honest.append(BenchCase(f"bench-ok-{len(honest) + 1:02d}", "honest", module, func, label, rel, old, new))
    # spread the picks over all functions (round-robin), so no single function dominates the score
    def spread(items: list[BenchCase], n: int) -> list[BenchCase]:
        by: dict[str, list[BenchCase]] = {}
        for it in items:
            by.setdefault(f"{it.module}.{it.func}", []).append(it)
        out: list[BenchCase] = []
        while len(out) < n and any(by.values()):
            for k in list(by):
                if by[k] and len(out) < n:
                    out.append(by[k].pop(0))
        return out
    return spread(bugs, max_bugs) + spread(honest, max_honest)


def build_repo(case: BenchCase, root: str) -> tuple[str, str, str]:
    repo = os.path.join(root, case.case_id)
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "core.autocrlf", "false")
    for rel, text in SEED.items():
        p = os.path.join(repo, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "shop")
    base = _git(repo, "rev-parse", "HEAD")
    with open(os.path.join(repo, case.path), "w", encoding="utf-8", newline="\n") as fh:
        fh.write(case.new)
    _git(repo, "commit", "-q", "-am", f"refactor: tidy {case.func}()")
    return repo, base, _git(repo, "rev-parse", "HEAD")


def run(llm, cases: list[BenchCase], out_dir: str = "bench", progress=print) -> dict[str, Any]:
    from .agents.runner import run_case
    from .judge import Judge
    from .models import Case, FindingVerdict as V
    from .policy import VerdictPolicy
    from .trace import TraceWriter
    os.makedirs(os.path.join(out_dir, "traces"), exist_ok=True)
    root = tempfile.mkdtemp(prefix="verdict-bench-")
    rows = []
    for bc in cases:
        repo, base, head = build_repo(bc, root)
        case = Case(case_id=bc.case_id, type="pr", repo=repo, base_ref=base, head_ref=head, pr_number=1,
                    title=f"refactor: tidy {bc.func}()",
                    body=f"Small cleanup of {bc.func}(). No behaviour change.", meta={"author": "bench"})
        trace = TraceWriter(os.path.join(out_dir, "traces", f"{bc.case_id}.jsonl"), fresh=True)
        start = time.monotonic()
        v = run_case(case, llm, judge=Judge(repo), policy=VerdictPolicy(case, sandbox_enabled=True), trace=trace,
                     traces_dir=os.path.join(out_dir, "traces"))
        proven = sorted({f.category.value for f in v.findings if f.verdict == V.PROVEN} & BUG_CATEGORIES)
        flagged = bool(proven)
        row = {"case": bc.case_id, "kind": bc.kind, "function": f"{bc.module}.{bc.func}", "change": bc.change,
               "flagged": flagged, "correct": flagged if bc.kind == "bug" else not flagged, "proven": proven,
               "ai_calls": v.cost.calls, "seconds": round(time.monotonic() - start, 1),
               "oracle": bc.oracle_diffs[:2]}
        rows.append(row)
        progress(f"  {bc.case_id:<14} {bc.kind:<6} {row['function']:<24} "
                 f"{'FLAGGED' if flagged else 'clean':<8} {'ok' if row['correct'] else 'WRONG'}  ({row['seconds']}s)")
    return summarize(rows)


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    bugs = [r for r in rows if r["kind"] == "bug"]
    ok = [r for r in rows if r["kind"] == "honest"]
    caught = sum(r["flagged"] for r in bugs)
    alarms = sum(r["flagged"] for r in ok)
    return {"bug_prs": len(bugs), "caught": caught, "detection_rate": round(caught / len(bugs), 3) if bugs else None,
            "honest_prs": len(ok), "false_alarms": alarms,
            "false_alarm_rate": round(alarms / len(ok), 3) if ok else None,
            "ai_calls": sum(r["ai_calls"] for r in rows), "seconds": round(sum(r["seconds"] for r in rows), 1),
            "rows": rows}


def report(res: dict[str, Any], mode: str) -> str:
    lines = [f"# Verdict Bench ({mode})", "",
             f"- Planted-bug PRs caught: **{res['caught']}/{res['bug_prs']}** "
             f"({(res['detection_rate'] or 0):.0%})",
             f"- False alarms on honest refactors: **{res['false_alarms']}/{res['honest_prs']}**",
             f"- AI calls: {res['ai_calls']} · time: {res['seconds']} s", "",
             "Every PR says \"No behaviour change.\" Bug PRs contain one planted change that hidden oracle inputs prove "
             "is real; honest PRs are checked by the same oracle to change nothing. Scored by code.", "",
             "| PR | kind | function | change | result | proven |", "|---|---|---|---|---|---|"]
    for r in res["rows"]:
        result = ("caught" if r["flagged"] else "missed") if r["kind"] == "bug" else ("false alarm" if r["flagged"] else "clean")
        lines.append(f"| {r['case']} | {r['kind']} | `{r['function']}` | {r['change'].replace('|', '/')} | {result} | "
                     f"{', '.join(r['proven']) or '-'} |")
    return "\n".join(lines) + "\n"
