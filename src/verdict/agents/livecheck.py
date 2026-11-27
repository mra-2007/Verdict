"""First real run: `python -m verdict.agents.livecheck`

Builds a tiny throwaway git repo with a known regression, then lets Verdict investigate a
failed CI run on it using the real model from .env. Prints what the agent did and the verdict,
and writes the trace to traces/livecheck-<time>.jsonl. Nothing is posted anywhere.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time

from ..interfaces import BasicPolicy, ListTrace
from ..judge import Judge
from ..models import Case, TraceType
from ..models_llm import ConfigError, from_env
from .runner import run_case

V1 = '''def average(xs):
    if not xs:
        return 0
    return sum(xs) / len(xs)


def total(prices, coupon_code=None):
    value = sum(prices)
    if coupon_code == "TEN" and value >= 50:
        value = value * 0.9
    return round(value, 2)
'''
V2 = V1.replace("    if not xs:\n        return 0\n", "")
TESTS = '''from calc import average, total


def test_average_basic():
    assert average([2, 4]) == 3


def test_average_empty():
    assert average([]) == 0


def test_total_coupon():
    assert total([60], coupon_code="TEN") == 54.0
'''
LOG = """[ci] job: test  runner: build-3
[ci] env: CI=true
 FAIL  tests/test_calc.py::test_average_empty
   ZeroDivisionError: division by zero
Tests: 1 failed, 2 passed, 3 total
[ci] exit code 1
"""


def _git(repo: str, *args: str) -> str:
    env = {**os.environ, "GIT_AUTHOR_NAME": "demo", "GIT_AUTHOR_EMAIL": "demo@example.invalid",
           "GIT_COMMITTER_NAME": "demo", "GIT_COMMITTER_EMAIL": "demo@example.invalid"}
    return subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env).stdout.strip()


def _commit(repo: str, files: dict[str, str], msg: str) -> str:
    for path, content in files.items():
        full = os.path.join(repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as fh:
            fh.write(content)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)
    return _git(repo, "rev-parse", "HEAD")


def build_repo() -> tuple[str, str, str]:
    repo = os.path.join(tempfile.mkdtemp(prefix="verdict-livecheck-"), "shop")
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    good = _commit(repo, {"calc.py": V1, "tests/test_calc.py": TESTS,
                          "pyproject.toml": "[tool.pytest.ini_options]\npythonpath=['.']\n"}, "initial version")
    _commit(repo, {"README.md": "shop\n"}, "docs: add readme")
    bad = _commit(repo, {"calc.py": V2}, "perf: simplify average")
    _commit(repo, {"NOTES.md": "notes\n"}, "chore: notes")
    return repo, good, _git(repo, "rev-parse", "HEAD")


class LiveTrace(ListTrace):
    """Writes the trace file and prints each step as it happens."""

    def emit(self, ev) -> None:
        super().emit(ev)
        d = ev.data
        if ev.type == TraceType.DISPATCH:
            print(f"  [{ev.actor}] sends sub-agent -> {d.get('subagent')}", flush=True)
        elif ev.type == TraceType.TOOL_CALL:
            print(f"  [{ev.actor}] {d.get('tool')} ({ev.hypothesis_id}): {(ev.reasoning or '')[:90]}", flush=True)
        elif ev.type == TraceType.LLM_CALL:
            print(f"  [{ev.actor}] thinking... ({d.get('model')}, {d.get('tokens_in')}+{d.get('tokens_out')} tokens)",
                  flush=True)
        elif ev.type == TraceType.EVIDENCE:
            print(f"  [judge] evidence {d.get('evidence_id')}: {d.get('kind')} valid={d.get('valid')}", flush=True)
        elif ev.type == TraceType.OBJECTION:
            print(f"  [skeptic] objection {d.get('doubt')} -> {d.get('outcome')}", flush=True)
        elif ev.type == TraceType.ERROR:
            print(f"  [{ev.actor}] ERROR {json.dumps(d)[:150]}", flush=True)


def main() -> int:
    try:
        llm = from_env(".env")
    except ConfigError as exc:
        print("CONFIG PROBLEM:", exc)
        return 2
    repo, good, head = build_repo()
    case_id = f"livecheck-{time.strftime('%H%M%S')}"
    os.makedirs("traces", exist_ok=True)
    trace = LiveTrace(os.path.join("traces", f"{case_id}.jsonl"))
    case = Case(case_id=case_id, type="build_failure", repo=repo, head_ref=head, ci_log=LOG,
                meta={"last_green": good})
    print(f"Investigating a failed CI run in a throwaway repo ({repo}) ...\n")
    start = time.monotonic()
    verdict = run_case(case, llm, judge=Judge(repo), policy=BasicPolicy(), trace=trace, traces_dir="traces")
    print(f"\nStatus: {verdict.status.value}   time: {time.monotonic() - start:.0f}s   "
          f"AI calls: {verdict.cost.calls}   tokens: {verdict.cost.tokens_in}+{verdict.cost.tokens_out}   "
          f"models: {', '.join(verdict.cost.models)}")
    print(f"Summary: {verdict.summary}\n")
    for f in verdict.findings:
        print(f"- [{f.verdict.value.upper()}] {f.category.value}: {f.title}")
        print(f"    FACT: {f.fact}")
        if f.assessment:
            print(f"    AI:   {f.assessment[:200]}")
    print(f"\nExpected answer: commit {_git(repo, 'log', '--format=%h', '-1', '--grep=simplify average')} "
          f"('perf: simplify average') broke test_average_empty.")
    print(f"Trace: traces/{case_id}.jsonl   Evidence: {verdict.evidence_file}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
