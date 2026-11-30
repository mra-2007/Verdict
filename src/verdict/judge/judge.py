"""The Judge: runs experiments and returns Evidence. The ONLY source of facts in Verdict.

Every method returns an `Evidence` record. Nothing here calls a model.
"""
from __future__ import annotations

import ast
import json
import os
import re
import shutil
import tempfile
import time
from contextlib import ExitStack
from typing import Any

from ..interfaces import TraceSink
from ..models import Evidence, EvidenceKind, TraceEvent, TraceType, sha256_text
from . import gitops
from .adapters import LanguageAdapter, TestRun, get_adapter
from .anticheat import check_patch
from .sandbox import DockerSandbox, LocalSandbox

EXCERPT_CHARS = 1500



def _passed_on(test_id: str, base_tests: dict[str, str]) -> bool:
    """Did this test pass on the old code? A module that failed to load on the new code ("::tests.test_x")
    counts as passing before when its tests ran and passed on the old code."""
    if base_tests.get(test_id) == "pass":
        return True
    if test_id.startswith("::") and base_tests.get(test_id) is None:
        mod = test_id[2:]
        return any(v == "pass" and (t.startswith(mod + "::") or t.startswith(mod + "."))
                   for t, v in base_tests.items())
    return False

class Judge:
    def __init__(self, repo_path: str, language: str | None = None, sandbox=None,
                 trace: TraceSink | None = None, case_id: str = "", timeout_s: int = 120):
        self.repo = os.path.abspath(repo_path)
        self.adapter: LanguageAdapter = get_adapter(language, self.repo)
        self.sandbox = sandbox or LocalSandbox(timeout_s=timeout_s)
        self.trace = trace
        self.case_id = case_id
        self.probes: dict[str, str] = {}
        self.evidence: dict[str, Evidence] = {}
        self._n = 0
        self._report_dir = tempfile.mkdtemp(prefix="verdict-reports-")
        self.in_container = isinstance(self.sandbox, DockerSandbox)
        self._prepared: set[str] = set()
        if self.in_container and hasattr(self.adapter, "python"):
            self.adapter.python = "python"      # interpreter inside the container image
        if self.in_container and getattr(self.adapter, "docker_image", None):
            self.sandbox.image = self.adapter.docker_image      # e.g. node:22-slim for JavaScript/TypeScript

    # ------------------------------------------------------------ basics
    def _next_id(self) -> str:
        self._n += 1
        return f"E{self._n}"

    def _record(self, kind: EvidenceKind, inputs: dict[str, Any], result: dict[str, Any],
                output: str = "", command: str | None = None, duration: float = 0.0,
                valid: bool = True, reason: str | None = None) -> Evidence:
        ev = Evidence(evidence_id=self._next_id(), kind=kind, inputs=inputs, command=command, result=result,
                      output_excerpt=output[-EXCERPT_CHARS:], output_sha256=sha256_text(output),
                      duration_s=round(duration, 2), valid=valid, invalid_reason=reason)
        self.evidence[ev.evidence_id] = ev
        if self.trace:
            self.trace.emit(TraceEvent(case_id=self.case_id, actor="judge", type=TraceType.EVIDENCE,
                                       data=ev.model_dump(mode="json")))
        return ev

    def get_evidence(self, evidence_id: str) -> Evidence | None:
        return self.evidence.get(evidence_id)

    def write_test(self, content: str, name: str | None = None) -> str:
        probe_id = name or f"P{len(self.probes) + 1}"
        self.probes[probe_id] = content
        return probe_id

    def resolve(self, ref: str) -> str:
        return gitops.resolve(self.repo, ref)

    def _selector(self, wt: str, test: str | None) -> str | None:
        """Place a probe file in the worktree if `test` is 'probe:<id>'; return the pytest selector."""
        if isinstance(test, str) and test.startswith("probe:"):
            pid = test.split(":", 1)[1]
            content = self.probes.get(pid)
            if content is None:
                raise KeyError(f"unknown probe {pid}")
            rel = self.adapter.probe_filename(pid)
            dest = os.path.join(wt, rel)
            os.makedirs(os.path.dirname(dest), exist_ok=True)
            with open(dest, "w", encoding="utf-8") as fh:
                fh.write(content)
            return rel
        return test

    def _prepare(self, wt: str) -> str | None:
        """Container mode: install dependencies once per worktree (network on, no secrets, no package scripts)."""
        if not self.in_container or wt in self._prepared or not hasattr(self.adapter, "sandbox_install_cmd"):
            return None
        res = self.sandbox.run(self.adapter.sandbox_install_cmd(wt), cwd=wt, network=True, timeout_s=600)
        self._prepared.add(wt)
        return None if res.exit_code == 0 else res.output[-800:]

    def _run(self, wt: str, test: str | None, env: dict[str, str] | None = None) -> TestRun:
        install_error = self._prepare(wt)
        if install_error:
            return TestRun(status="error", exit_code=1, output="[verdict] dependency install failed\n" + install_error)
        selector = self._selector(wt, test)
        scope = getattr(self, "test_scope", None)
        if selector is None and scope:          # big repo: "the suite" = the test files the change can reach
            selector = [f for f in scope if os.path.exists(os.path.join(wt, f))] or None
        if self.in_container:
            report = os.path.join(wt, ".verdict-report.xml")
            cmd = self.adapter.test_cmd(selector, ".verdict-report.xml",
                                        **({"repo_path": wt} if self.adapter.name != "python" else {}))
            env = {**getattr(self.adapter, "sandbox_env", lambda: {})(), **(env or {})}
        else:
            report = os.path.join(self._report_dir, f"r{time.monotonic_ns()}.xml")
            cmd = self.adapter.test_cmd(selector, report, **({"repo_path": wt} if self.adapter.name != "python" else {}))
        if os.path.exists(report):
            os.remove(report)
        res = self.sandbox.run(cmd, cwd=wt, env=env, network=False)
        tr = self.adapter.parse(res.exit_code, res.output, report)
        if selector is None and tr.ran == 0 and self.adapter.name == "python" and not (res.timed_out or res.stopped) \
                and "no tests ran" in (res.output or "")[-400:]:
            # the project names its tests differently from pytest's default (e.g. tqdm: tests_*.py, collected by
            # nose before): name the test files explicitly instead of reporting "the suite could not run"
            files = sorted(_files(wt, _looks_like_test_file))[:400]
            if files:
                if os.path.exists(report):
                    os.remove(report)
                cmd = self.adapter.test_cmd(files, ".verdict-report.xml" if self.in_container else report)
                res = self.sandbox.run(cmd, cwd=wt, env=env, network=False)
                tr = self.adapter.parse(res.exit_code, res.output, report)
        if selector is None and res.timed_out and not res.stopped and self.adapter.name == "python":
            # the whole suite is too slow (e.g. youtube-dl: network tests): rather than learn nothing, run the
            # test files that import a changed module, and say so in the result
            near = _near_tests(wt, getattr(self, "changed_hint", []))
            for pick in (near[:3], near[:1]):       # the closest files; still too slow: only the closest one
                if not pick:
                    break
                if os.path.exists(report):
                    os.remove(report)
                cmd = self.adapter.test_cmd(pick, ".verdict-report.xml" if self.in_container else report)
                res = self.sandbox.run(cmd, cwd=wt, env=env, network=False)
                tr = self.adapter.parse(res.exit_code, res.output, report)
                self.test_scope = pick      # later experiments skip the slow full suite too
                self.scope_note = (f"test files that import the changed code ({len(pick)}); "
                                   "the full suite did not finish in time")
                if not res.timed_out or res.stopped:
                    break
        tr.duration_s, tr.timed_out, tr.command = res.duration_s, res.timed_out, res.command
        if res.timed_out or res.stopped:
            tr.status = "error"
        return tr

    def suite_label(self) -> str:
        return getattr(self, "scope_note", "") or "full suite"

    @staticmethod
    def _first_message(tr: TestRun) -> str:
        return next(iter(tr.failure_messages.values()), "")

    # ------------------------------------------------------------ experiments
    def run_tests(self, ref: str, test: str | None = None, env: dict[str, str] | None = None) -> Evidence:
        with gitops.worktree(self.repo, ref) as wt:
            tr = self._run(wt, test, env)
        return self._record(EvidenceKind.RUN_TESTS, {"ref": ref, "test": test, "env": env or {}},
                            {"status": tr.status, "ran": tr.ran, "passed": tr.passed, "failed": tr.failed,
                             "errors": tr.errors, "failing": [k for k, v in tr.tests.items() if v != "pass"][:30],
                             "first_failure": self._first_message(tr)},
                            tr.output, tr.command, tr.duration_s, valid=tr.status != "error" or tr.ran > 0,
                            reason=None if tr.status != "error" else "tests could not run (collection/setup error)")

    def compare_before_after(self, test: str, base: str, head: str, confirm_runs: int = 2,
                             env: dict[str, str] | None = None) -> Evidence:
        outs_b, outs_h, msgs = [], [], {}
        out_text, dur = "", 0.0
        with ExitStack() as stack:
            wb = stack.enter_context(gitops.worktree(self.repo, base))
            wh = stack.enter_context(gitops.worktree(self.repo, head))
            rb, rh = self._run(wb, test, env), self._run(wh, test, env)
            outs_b.append(rb.status), outs_h.append(rh.status)
            msgs = {"base": self._first_message(rb), "head": self._first_message(rh)}
            out_text = f"--- base ---\n{rb.output[-700:]}\n--- head ---\n{rh.output[-700:]}"
            dur = rb.duration_s + rh.duration_s
            if rb.status != rh.status:
                for _ in range(confirm_runs):
                    outs_b.append(self._run(wb, test, env).status)
                    outs_h.append(self._run(wh, test, env).status)
        stable = len(set(outs_b)) == 1 and len(set(outs_h)) == 1
        base_o, head_o = outs_b[0], outs_h[0]
        valid, reason = True, None
        if base_o == "error" and head_o == "error":
            valid, reason = False, "test errors on both versions (bad test)"
        elif base_o == "error":
            valid, reason = False, "test errors on base (cannot compare)"
        elif not stable:
            valid, reason = False, "results not stable across repeat runs (possibly flaky)"
        return self._record(EvidenceKind.COMPARE_BEFORE_AFTER,
                            {"test": test, "base": base, "head": head, "env": env or {}},
                            {"base": base_o, "head": head_o, "transition": f"{base_o}->{head_o}",
                             "stable": stable, "stable_runs": len(outs_b), "base_runs": outs_b,
                             "head_runs": outs_h, "messages": msgs},
                            out_text, f"{self.adapter.name} test {test}", dur, valid, reason)

    def rerun(self, test: str, ref: str, n: int = 10, env: dict[str, str] | None = None) -> Evidence:
        n = max(1, min(n, 30))
        outcomes, last = [], None
        with gitops.worktree(self.repo, ref) as wt:
            for _ in range(n):
                last = self._run(wt, test, env)
                outcomes.append(last.status)
        passes = outcomes.count("pass")
        fails = outcomes.count("fail")
        errors = outcomes.count("error")
        return self._record(EvidenceKind.RERUN, {"test": test, "ref": ref, "n": n, "env": env or {}},
                            {"passes": passes, "fails": fails, "errors": errors, "n": n,
                             "flaky": 0 < passes < n and errors == 0, "outcomes": outcomes,
                             "first_failure": self._first_message(last) if last else ""},
                            last.output if last else "", last.command if last else None,
                            valid=errors < n, reason=None if errors < n else "test could not run")

    def bisect(self, test: str, good: str, bad: str, env: dict[str, str] | None = None) -> Evidence:
        commits = gitops.commits_between(self.repo, good, bad)
        tested: dict[str, str] = {}
        with gitops.worktree(self.repo, good) as wt:
            def outcome(sha: str) -> str:
                gitops.git(wt, "checkout", "--detach", "-f", sha)
                gitops.git(wt, "clean", "-fdq")
                tested[sha] = self._run(wt, test, env).status
                return tested[sha]
            if outcome(self.resolve(good)) != "pass":
                return self._record(EvidenceKind.BISECT, {"test": test, "good": good, "bad": bad},
                                    {"first_bad": None, "tested": tested}, valid=False,
                                    reason="test does not pass on the 'good' commit")
            if not commits or outcome(commits[-1]) != "fail":
                return self._record(EvidenceKind.BISECT, {"test": test, "good": good, "bad": bad},
                                    {"first_bad": None, "tested": tested}, valid=False,
                                    reason="test does not fail on the 'bad' commit")
            lo, hi = 0, len(commits) - 1          # commits[hi] is known bad
            while lo < hi:
                mid = (lo + hi) // 2
                if outcome(commits[mid]) == "fail":
                    hi = mid
                else:
                    lo = mid + 1
            first_bad = commits[hi]
        subject = gitops.git(self.repo, "log", "-1", "--format=%s", first_bad).strip()
        return self._record(EvidenceKind.BISECT, {"test": test, "good": good, "bad": bad},
                            {"first_bad": first_bad, "first_bad_subject": subject, "steps": len(tested),
                             "tested": tested, "candidates": len(commits)})

    def changed_source_lines(self, base: str, head: str) -> dict[str, list[int]]:
        lines = gitops.changed_lines(self.repo, base, head)
        if self.adapter.name == "python":
            ext: tuple[str, ...] = (".py",)
        elif self.adapter.name == "javascript":
            from .adapters.js import JS_EXT
            ext = JS_EXT
        else:
            ext = ()
        return {f: ls for f, ls in lines.items()
                if (not ext or f.endswith(ext)) and not self.adapter.is_test_file(f)}

    def mutate(self, ref: str, files_lines: dict[str, list[int]] | None = None, base: str | None = None,
               max_mutants: int = 10, test: str | None = None) -> Evidence:
        if files_lines is None:
            if base is None:
                raise ValueError("mutate needs files_lines or base")
            files_lines = self.changed_source_lines(base, ref)
        results: list[dict[str, Any]] = []
        with gitops.worktree(self.repo, ref) as wt:
            baseline = self._run(wt, test)
            if baseline.status != "pass":
                return self._record(EvidenceKind.MUTATE, {"ref": ref, "files_lines": files_lines},
                                    {"mutants": [], "baseline": baseline.status}, baseline.output,
                                    valid=False, reason="tests do not pass before mutation")
            results = self._run_mutants(wt, files_lines, test, max_mutants)
        killed = sum(r["outcome"] == "killed" for r in results)
        survived = [r for r in results if r["outcome"] == "survived"]
        return self._record(EvidenceKind.MUTATE, {"ref": ref, "files_lines": files_lines, "test": test},
                            {"mutants": results, "killed": killed, "survived": len(survived),
                             "invalid": sum(r["outcome"] == "invalid" for r in results),
                             "survivors": [r["mutant"] for r in survived]},
                            valid=bool(results), reason=None if results else "no mutable lines found")

    def _run_mutants(self, wt: str, files_lines: dict[str, list[int]], test: str | None,
                     max_mutants: int) -> list[dict[str, Any]]:
        results: list[dict[str, Any]] = []
        budget = max_mutants
        for file, lines in files_lines.items():
            path = os.path.join(wt, file)
            if budget <= 0 or not os.path.exists(path):
                continue
            with open(path, encoding="utf-8", errors="replace") as fh:
                original = fh.read()
            try:
                for m in self.adapter.mutants(original, file, lines, limit=budget):
                    src_lines = original.splitlines(keepends=True)
                    ln = src_lines[m.line - 1]
                    src_lines[m.line - 1] = ln[:m.col_start] + m.replacement + ln[m.col_end:]
                    with open(path, "w", encoding="utf-8") as fh:
                        fh.write("".join(src_lines))
                    tr = self._run(wt, test)
                    outcome = {"fail": "killed", "pass": "survived"}.get(tr.status, "invalid")
                    if tr.status == "fail" and tr.ran == 0:
                        outcome = "invalid"
                    results.append({"mutant": m.label(), "file": m.file, "line": m.line,
                                    "original": m.original, "replacement": m.replacement, "outcome": outcome,
                                    "killed_by": [k for k, v in tr.tests.items() if v == "fail"][:5]})
                    budget -= 1
            finally:
                with open(path, "w", encoding="utf-8") as fh:
                    fh.write(original)
        return results

    def check_vaccine(self, test: str, ref: str, files_lines: dict[str, list[int]],
                      max_mutants: int = 10) -> Evidence:
        """A new test is a verified vaccine if it passes on `ref` AND catches at least one planted bug."""
        with gitops.worktree(self.repo, ref) as wt:
            own = self._run(wt, test)
            results = self._run_mutants(wt, files_lines, test, max_mutants) if own.status == "pass" else []
        kills = [r["mutant"] for r in results if r["outcome"] == "killed"]
        verified = own.status == "pass" and bool(kills)
        reason = None if verified else ("new test does not pass on head" if own.status != "pass"
                                        else "new test catches none of the planted bugs")
        return self._record(EvidenceKind.VERIFY_VACCINE, {"test": test, "ref": ref, "files_lines": files_lines},
                            {"head": own.status, "killed": len(kills), "total": len(results), "kills": kills[:5],
                             "verified": verified},
                            own.output, own.command, own.duration_s, valid=own.status != "error",
                            reason=reason if own.status == "error" else None)

    def run_old_tests_on_new(self, base: str, head: str) -> Evidence:
        try:
            self.changed_hint = list(self.changed_source_lines(base, head))
        except Exception:
            pass
        with ExitStack() as stack:
            wb = stack.enter_context(gitops.worktree(self.repo, base))
            wh = stack.enter_context(gitops.worktree(self.repo, head))
            base_tests = _files(wb, self.adapter.is_test_file)
            for rel in _files(wh, self.adapter.is_test_file):
                if rel not in base_tests:
                    os.remove(os.path.join(wh, rel))
            for rel in base_tests:
                dest = os.path.join(wh, rel)
                os.makedirs(os.path.dirname(dest), exist_ok=True)
                shutil.copy2(os.path.join(wb, rel), dest)
            tr = self._run(wh, None)
            failing = [k for k, v in tr.tests.items() if v in ("fail", "error")]
            before: list[str] = []
            flaky: list[str] = []
            if failing:     # a test that already fails on the old code is not the change's doing: run base to know
                tb = self._run(wb, None)
                before = [k for k in failing if not _passed_on(k, tb.tests)]
                failing = [k for k in failing if _passed_on(k, tb.tests)]
            if failing:     # alone, on both versions again: a test hurt by another test's leftovers is not proof
                nodes = {k: _node_id(wh, k) for k in failing}
                sel = sorted({n for n in nodes.values() if n})
                if sel:
                    ah, ab = self._run(wh, sel), self._run(wb, sel)
                    flaky = [k for k, n in nodes.items() if n and (ah.tests.get(k) == "pass" or ab.tests.get(k) != "pass")]
                    failing = [k for k in failing if k not in flaky]
                    before += [k for k in flaky if ab.tests.get(k) not in (None, "pass")]
        return self._record(EvidenceKind.RUN_OLD_TESTS_ON_NEW, {"base": base, "head": head},
                            {"status": tr.status, "ran": tr.ran, "failing": failing[:30],
                             "already_failing_on_base": before[:30], "unstable": flaky[:30],
                             "suite_scope": self.suite_label(),
                             "messages": {k: v for k, v in list(tr.failure_messages.items()) if k in failing[:5]}},
                            tr.output, tr.command, tr.duration_s,
                            valid=tr.ran > 0, reason=None if tr.ran > 0 else "old tests could not run")

    def verify_patch(self, patch: str, ref: str, target: str | None = None) -> Evidence:
        violations = check_patch(patch)
        if violations:
            return self._record(EvidenceKind.VERIFY_PATCH, {"ref": ref, "target": target, "patch": patch[:20000]},
                                {"applied": False, "anti_cheat": violations, "verified": False},
                                valid=False, reason="patch weakens tests or edits protected files")
        if not patch.endswith("\n"):
            patch += "\n"
        with gitops.worktree(self.repo, ref) as wt:
            applied, errors = False, []
            for opts in (["-p1"], ["-p0"], ["-p1", "--recount"], ["-p0", "--recount"],
                         ["-p1", "--recount", "--ignore-whitespace"], ["-p0", "--recount", "--ignore-whitespace"]):
                try:
                    gitops.git(wt, "apply", *opts, "-", input_text=patch)
                    applied = True
                    break
                except gitops.GitError as exc:
                    errors.append(str(exc)[:200])
            if not applied:
                return self._record(EvidenceKind.VERIFY_PATCH, {"ref": ref, "target": target, "patch": patch[:20000]},
                                    {"applied": False, "verified": False}, "\n".join(errors[:2]),
                                    valid=False, reason="patch does not apply (use a unified diff with a/ and b/ paths)")
            tgt = self._run(wt, target) if target else None
            suite = self._run(wt, None)
        verified = (tgt is None or tgt.status == "pass") and suite.status == "pass"
        return self._record(EvidenceKind.VERIFY_PATCH, {"ref": ref, "target": target, "patch": patch[:20000]},
                            {"applied": True, "target": tgt.status if tgt else None, "suite": suite.status,
                             "suite_failing": [k for k, v in suite.tests.items() if v != "pass"][:20],
                             "suite_scope": self.suite_label(),
                             "verified": verified, "anti_cheat": []},
                            suite.output, suite.command, suite.duration_s)

    @staticmethod
    def _apply(wt: str, patch: str) -> tuple[bool, list[str]]:
        errors: list[str] = []
        for opts in (["-p1"], ["-p0"], ["-p1", "--recount"], ["-p1", "--recount", "--ignore-whitespace"]):
            try:
                gitops.git(wt, "apply", *opts, "-", input_text=patch)
                return True, errors
            except gitops.GitError as exc:
                errors.append(str(exc)[:200])
        return False, errors

    def verify_fix(self, ref: str, patch: str, must: list[dict[str, str]], keep: list[dict[str, str]]) -> Evidence:
        """Fix-it check (code only): apply a candidate fix on top of `ref`, then require that
        every `must` expectation now holds, every `keep` expectation still holds, and the test suite passes."""
        inputs = {"ref": ref, "patch": patch[:20000], "must": must, "keep": keep}
        violations = check_patch(patch)
        if violations:
            return self._record(EvidenceKind.VERIFY_FIX, inputs, {"applied": False, "verified": False,
                                                                  "anti_cheat": violations},
                                valid=False, reason="fix weakens tests or edits protected files")
        if not patch.endswith("\n"):
            patch += "\n"
        with gitops.worktree(self.repo, ref) as wt:
            applied, errors = self._apply(wt, patch)
            if not applied:
                return self._record(EvidenceKind.VERIFY_FIX, inputs, {"applied": False, "verified": False},
                                    "\n".join(errors[:2]), valid=False, reason="fix does not apply")
            gitops.git(wt, "add", "-A")            # commit first: test runs leave caches that must not be committed
            gitops.git(wt, "-c", "user.name=Verdict", "-c", "user.email=verdict@localhost", "-c", "commit.gpgsign=false",
                       "commit", "-q", "--no-verify", "-m", "verdict: candidate fix")
            fixed = gitops.git(wt, "rev-parse", "HEAD").strip()
            suite = self._run(wt, None)
        gitops.git(self.repo, "update-ref", f"refs/verdict/fix-{fixed[:12]}", fixed, check=False)
        ev = self.check_contracts(ref, fixed, list(must) + list(keep), source="fix check", limit=16)
        rows = {"".join(str(x.get("call", "")).split()): x for x in ev.result.get("contracts", [])} if ev.valid else {}

        def status(items: list[dict[str, str]]) -> list[dict[str, Any]]:
            out = []
            for it in items:
                row = rows.get("".join(it["call"].split()))
                out.append({"call": it["call"], "expect": it["expect"], "holds": bool(row and row.get("ran")
                                                                                     and row.get("holds_head")),
                            "now": row.get("head") if row else "not run"})
            return out
        must_s, keep_s = status(must), status(keep)
        suite_ok = suite.status == "pass" or (suite.status == "error" and not suite.tests)
        verified = bool(ev.valid and must_s and all(m["holds"] for m in must_s) and all(k["holds"] for k in keep_s)
                        and suite_ok)
        return self._record(EvidenceKind.VERIFY_FIX, inputs,
                            {"applied": True, "fixed_ref": fixed, "suite": suite.status if suite.tests else "no tests",
                             "suite_failing": [k for k, v in suite.tests.items() if v != "pass"][:20],
                             "suite_scope": self.suite_label(), "must": must_s, "keep": keep_s,
                             "contracts_evidence": ev.evidence_id, "verified": verified, "anti_cheat": []},
                            suite.output, suite.command, suite.duration_s)

    def solver_diff(self, base: str, head: str, targets: list[dict[str, Any]]) -> Evidence:
        """Solver proof: CrossHair/Z3 searches all inputs of each target function for a base/head difference;
        every input it finds is then run for real on base and head (a contract) - only that run proves anything."""
        from . import solver as S
        from .adapters.python import top_functions
        targets = [t for t in (targets or []) if isinstance(t, dict) and t.get("func")][:S.MAX_FUNCS]
        inputs = {"base": base, "head": head, "targets": targets}
        if self.adapter.name != "python":
            return self._record(EvidenceKind.SOLVER_DIFF, inputs, {"results": []}, valid=False,
                                reason="the solver is supported for Python repositories")
        if not targets:
            return self._record(EvidenceKind.SOLVER_DIFF, inputs, {"results": []}, valid=False,
                                reason='give targets: [{"func": "total", "types": {"prices": "list[float]"}}]')
        results: list[dict[str, Any]] = []
        with ExitStack() as stack:
            wts = {"base": stack.enter_context(gitops.worktree(self.repo, base)),
                   "head": stack.enter_context(gitops.worktree(self.repo, head))}
            funcs = top_functions(wts["head"]) | top_functions(wts["base"])
            changed = {f[:-3].replace("/", ".") for f in self.changed_source_lines(base, head) if f.endswith(".py")}
            install_error = self._prepare(wts["head"])
            if install_error:
                return self._record(EvidenceKind.SOLVER_DIFF, inputs, {"results": []}, install_error, valid=False,
                                    reason="dependency install failed")
            wt = wts["head"]
            folder = os.path.join(wt, S.WRAPPER)
            os.makedirs(folder, exist_ok=True)
            for n, t in enumerate(targets, 1):
                func = str(t["func"]).split(".")[-1]
                module = str(t.get("module") or "") or (str(t["func"]).rsplit(".", 1)[0] if "." in str(t["func"]) else "")
                if not module:
                    found = sorted((k.rsplit(".", 1)[0] for k in funcs if k.rsplit(".", 1)[1] == func),
                                   key=lambda m: (m not in changed, m))
                    module = found[0] if found else ""
                row: dict[str, Any] = {"func": func, "module": module, "difference": False}
                rel_b, rel_h = S.module_file(wts["base"], module), S.module_file(wts["head"], module)
                if not module or not rel_b or not rel_h or f"{module}.{func}" not in funcs:
                    results.append({**row, "skipped": "function is not defined in both versions of this repository"})
                    continue
                src_b = open(os.path.join(wts["base"], rel_b), encoding="utf-8", errors="replace").read()
                src_h = open(os.path.join(wt, rel_h), encoding="utf-8", errors="replace").read()
                pb, ph = S.signature(src_b, func), S.signature(src_h, func)
                if not pb or not ph or len(pb) != len(ph):
                    results.append({**row, "skipped": "signature changed or unsupported (the API check covers renames)"})
                    continue
                types = {str(k): str(v) for k, v in (t.get("types") or {}).items()} if isinstance(t.get("types"), dict) else {}
                for pb_i, ph_i in zip(pb, ph):
                    types.setdefault(ph_i["name"], ph_i.get("annotation") or pb_i.get("annotation") or "")
                tag = f"{n}_{module.replace('.', '_')}"
                with open(os.path.join(folder, f"verdict_base_{tag}.py"), "w", encoding="utf-8") as fh:
                    fh.write(src_b)
                with open(os.path.join(folder, f"verdict_head_{tag}.py"), "w", encoding="utf-8") as fh:
                    fh.write(src_h)
                wrap = S.wrapper_source(f"verdict_base_{tag}", f"verdict_head_{tag}", func, ph, types)
                if wrap is None:
                    missing = [p["name"] for p in ph if not types.get(p["name"]) or not S.safe_type(types[p["name"]])]
                    results.append({**row, "skipped": "needs simple types for: " + ", ".join(missing)})
                    continue
                with open(os.path.join(folder, f"verdict_solver_wrap_{n}.py"), "w", encoding="utf-8") as fh:
                    fh.write(wrap)
                if self.in_container:
                    env = {"PYTHONPATH": f"{S.WRAPPER}:.verdict-deps:."}
                else:
                    env = {"PYTHONPATH": os.pathsep.join([folder, wt])}
                cmd = [self.adapter.python, "-m", "crosshair", "diffbehavior", f"verdict_solver_wrap_{n}.base",
                       f"verdict_solver_wrap_{n}.head", "--per_condition_timeout", "8",
                       "--max_uninteresting_iterations", "40"]
                res = self.sandbox.run(cmd, cwd=wt, env=env, network=False, timeout_s=S.PER_FUNC_TIMEOUT_S)
                if "No module named crosshair" in res.output:
                    results.append({**row, "skipped": "solver not installed (pip install crosshair-tool)"})
                    continue
                hit = S.parse(res.output)
                row.update({"types": {p["name"]: types.get(p["name"]) for p in ph},
                            "searched_s": round(res.duration_s, 1), "timed_out": res.timed_out})
                if hit:
                    row.update({"difference": True, "input": hit["args"], "solver_base": hit["base"][:200],
                                "solver_head": hit["head"][:200], "call": S.call_from(func, hit["args"], ph)})
                else:
                    row["note"] = ("no difference found within the time limit" if res.timed_out
                                   else "no difference found")
                results.append(row)
        for r in results:                       # try simpler inputs that still show the difference (readability)
            if r.get("call"):
                r["call"] = self._simplest_difference(base, head, r["call"]) or r["call"]
        calls = [r["call"] for r in results if r.get("call")]
        confirm = None
        if calls:
            confirm = self.check_contracts(base, head, [{"call": c, "expect": "same_as_base"} for c in calls],
                                           source="solver", limit=len(calls),
                                           meta={"solver_inputs": {r["call"]: r["input"] for r in results if r.get("call")}})
            rows = {"".join(str(x.get("call", "")).split()): x for x in confirm.result.get("contracts", [])} \
                if confirm.valid else {}
            for r in results:
                if r.get("call"):
                    x = rows.get("".join(r["call"].split()))
                    r["confirmed"] = bool(x and x.get("changed"))
        return self._record(EvidenceKind.SOLVER_DIFF, inputs,
                            {"results": results, "contracts_evidence": confirm.evidence_id if confirm else None,
                             "confirmed": [r["call"] for r in results if r.get("confirmed")]})

    def shadow_replay(self, base: str, head: str) -> Evidence:
        """Record real calls into the changed functions while the BASE test suite runs, replay them on base and
        head as contracts (same_as_base), and learn simple rules base always followed (code only, no AI)."""
        from . import shadow as SH
        inputs = {"base": base, "head": head}
        if self.adapter.name != "python":
            return self._record(EvidenceKind.SHADOW_REPLAY, inputs, {"recorded": {}}, valid=False,
                                reason="shadow replay is supported for Python repositories")
        changed = self.changed_functions(base, head)[:SH.MAX_FUNCS]
        targets = [f"{m}.{f}" for m, f, _ in changed]
        inputs["targets"] = targets
        if not targets:
            return self._record(EvidenceKind.SHADOW_REPLAY, inputs, {"recorded": {}}, valid=False,
                                reason="no changed module-level Python function")
        with gitops.worktree(self.repo, base) as wb:
            folder = os.path.join(wb, SH.FOLDER)
            os.makedirs(folder, exist_ok=True)
            with open(os.path.join(folder, SH.PLUGIN + ".py"), "w", encoding="utf-8") as fh:
                fh.write(SH.PLUGIN_SOURCE)
            path = (f"{SH.FOLDER}:.verdict-deps:." if self.in_container else os.pathsep.join([folder, wb]))
            env = {"VERDICT_SHADOW_TARGETS": json.dumps(targets), "VERDICT_SHADOW_MAX": str(SH.MAX_PER_FUNC),
                   "PYTEST_ADDOPTS": f"-p {SH.PLUGIN}", "PYTHONPATH": path}
            tr = self._run(wb, None, env=env)
            recorded = SH.read(wb)
        counts = {t: len(recorded.get(t, [])) for t in targets}
        calls = SH.calls_from(recorded)
        result: dict[str, Any] = {"recorded": counts, "suite": tr.status, "untested": [t for t in targets if not counts[t]]}
        if not calls:
            return self._record(EvidenceKind.SHADOW_REPLAY, inputs, result, tr.output[-1500:],
                                valid=tr.ran > 0, reason=None if tr.ran > 0 else "the base test suite could not run")
        ev = self.check_contracts(base, head, [{"call": c, "expect": "same_as_base"} for _, c in calls],
                                  source="shadow replay", limit=len(calls), stable=True)
        rows = ev.result.get("contracts", []) if ev.valid else []
        amp_rows: list[dict[str, Any]] = []
        variants = SH.amplified(recorded, {c for _, c in calls})
        if variants:        # a separate run: a variant that hangs can never cost the recorded calls their result
            ev2 = self.check_contracts(base, head, [{"call": c, "expect": "same_as_base"} for _, c in variants],
                                       source="shadow replay (amplified inputs)", limit=len(variants), stable=True)
            amp_rows = ev2.result.get("contracts", []) if ev2.valid else []
            result["amplified_evidence"] = ev2.evidence_id
        by_func: dict[str, list[dict[str, Any]]] = {}
        for x in rows:                                   # rules come from the real inputs only
            by_func.setdefault(f"{x.get('module')}.{x.get('func')}", []).append(x)
        rules = {t: SH.learn_rules(by_func.get(t, [])) for t in targets}
        broken = []
        for x in rows + amp_rows:
            if x.get("changed"):
                t = f"{x.get('module')}.{x.get('func')}"
                hit = [r for r in rules.get(t, []) if SH.broken_rule(r, str(x.get("head", "")))]
                broken.append({"call": x["call"], "base": x.get("base"), "head": x.get("head"), "rules_broken": hit,
                               **({"amplified": True} if x in amp_rows else {})})
        result.update({"replayed": len(rows), "amplified": len(amp_rows), "changed": len(broken), "rules": rules,
                       "differences": broken[:10], "contracts_evidence": ev.evidence_id})
        return self._record(EvidenceKind.SHADOW_REPLAY, inputs, result, tr.output[-1500:])

    def _simplest_difference(self, base: str, head: str, call: str) -> str | None:
        """One shrinking round: simpler literal inputs that still differ between base and head (or None)."""
        from . import fuzz as F
        try:
            node = ast.parse(call, mode="eval").body
            func = node.func.id
            args = [ast.literal_eval(a) for a in node.args]
            kwargs = {k.arg: ast.literal_eval(k.value) for k in node.keywords}
        except Exception:
            return None
        import math
        nice = (0.001, 0.005, 0.01, 0.5, 1.005, 2.675, 10.0)

        def variants(v):            # sign-preserving "human" numbers in place of an unreadable float
            if isinstance(v, float) and v != 0:
                return [math.copysign(x, v) for x in nice]
            if isinstance(v, list) and v:
                return [[w] + v[1:] for w in variants(v[0])] + ([v[:1]] if len(v) > 1 else [])
            return []
        pairs = list(F.shrink_candidates(args, kwargs, limit=12))
        for i, v in enumerate(args):
            pairs += [(args[:i] + [w] + args[i + 1:], kwargs) for w in variants(v)]
        cands = []
        for a, k in pairs:
            text = f"{func}({', '.join([repr(x) for x in a] + [f'{n}={v!r}' for n, v in k.items()])})"
            if len(text) < len(call) and text not in cands:
                cands.append(text)
        cands = cands[:24]
        if not cands:
            return None
        ev = self.check_contracts(base, head, [{"call": c, "expect": "same_as_base"} for c in cands],
                                  source="solver shrink", limit=len(cands))
        hits = [x["call"] for x in ev.result.get("contracts", []) if ev.valid and x.get("changed")]
        self.evidence.pop(ev.evidence_id, None)   # helper run, not a fact of its own (the confirm run is)
        return min(hits, key=len) if hits else None

    def files_after_revert(self, ref: str, commit: str) -> dict[str, str] | None:
        """New contents of the files a revert changes (None if it deletes/adds files or does not apply)."""
        with gitops.worktree(self.repo, ref) as wt:
            try:
                gitops.git(wt, "-c", "user.name=Verdict", "-c", "user.email=verdict@localhost", "revert",
                           "--no-edit", commit)
            except gitops.GitError:
                return None
            status = gitops.git(wt, "diff", "--name-status", "HEAD~1", "HEAD").split("\n")
            files: dict[str, str] = {}
            for line in status:
                if not line.strip():
                    continue
                code, path = line.split("\t", 1)
                if code != "M":
                    return None
                with open(os.path.join(wt, path), encoding="utf-8") as fh:
                    files[path] = fh.read()
            return files

    def files_after_patch(self, ref: str, patch: str) -> dict[str, str] | None:
        if not patch.endswith("\n"):
            patch += "\n"
        with gitops.worktree(self.repo, ref) as wt:
            applied, _ = self._apply(wt, patch)
            if not applied:
                return None
            names = gitops.git(wt, "diff", "--name-status").split("\n")
            files: dict[str, str] = {}
            for line in names:
                if not line.strip():
                    continue
                code, path = line.split("\t", 1)
                if code != "M":
                    return None
                with open(os.path.join(wt, path), encoding="utf-8") as fh:
                    files[path] = fh.read()
            return files

    def verify_revert(self, commit: str, ref: str, test: str) -> Evidence:
        with gitops.worktree(self.repo, ref) as wt:
            before = self._run(wt, test)
            try:
                gitops.git(wt, "revert", "--no-edit", commit)
            except gitops.GitError as exc:
                return self._record(EvidenceKind.VERIFY_REVERT, {"commit": commit, "ref": ref, "test": test},
                                    {"before": before.status, "reverted": False}, str(exc),
                                    valid=False, reason="revert does not apply cleanly")
            after = self._run(wt, test)
            suite = self._run(wt, None)
        fixed = before.status == "fail" and after.status == "pass"
        return self._record(EvidenceKind.VERIFY_REVERT, {"commit": commit, "ref": ref, "test": test},
                            {"before": before.status, "after": after.status, "suite_after": suite.status,
                             "suite_scope": self.suite_label(),
                             "reverted": True, "revert_fixes": fixed},
                            after.output, after.command, after.duration_s,
                            valid=before.status != "error", reason=None if before.status != "error" else
                            "reproduction errors before revert")

    def api_diff(self, base: str, head: str) -> Evidence:
        with ExitStack() as stack:
            api_b = self.adapter.public_api(stack.enter_context(gitops.worktree(self.repo, base)))
            api_h = self.adapter.public_api(stack.enter_context(gitops.worktree(self.repo, head)))
        removed = sorted(set(api_b) - set(api_h))
        changed = sorted(k for k in set(api_b) & set(api_h) if api_b[k] != api_h[k])
        added = sorted(set(api_h) - set(api_b))
        return self._record(EvidenceKind.API_DIFF, {"base": base, "head": head},
                            {"removed": removed, "changed": {k: [api_b[k], api_h[k]] for k in changed},
                             "added": added, "breaking": bool(removed or changed)})


    # ------------------------------------------------------------ contracts
    def changed_functions(self, base: str, head: str) -> list[tuple[str, str, int]]:
        """Module-level functions whose code differs between base and head (present in both)."""
        from .adapters.python import top_functions
        if self.adapter.name == "javascript":
            from .adapters.js import top_functions as js_top
            with ExitStack() as stack:
                fb = js_top(stack.enter_context(gitops.worktree(self.repo, base)))
                fh = js_top(stack.enter_context(gitops.worktree(self.repo, head)))
            return [(k.split("::", 1)[0], k.split("::", 1)[1], fh[k][1])
                    for k in sorted(set(fb) & set(fh)) if fb[k][0] != fh[k][0]]
        if self.adapter.name != "python":
            return []
        with ExitStack() as stack:
            fb = top_functions(stack.enter_context(gitops.worktree(self.repo, base)))
            fh = top_functions(stack.enter_context(gitops.worktree(self.repo, head)))
        return [(k.rsplit(".", 1)[0], k.rsplit(".", 1)[1], fh[k][1])
                for k in sorted(set(fb) & set(fh)) if fb[k][0] != fh[k][0]]

    def check_contracts(self, base: str, head: str, raw: list[Any], source: str = "agent",
                        limit: int = 12, meta: dict[str, Any] | None = None, stable: bool = False) -> Evidence:
        """Run AI-written one-line contracts (or fallback calls) on base and head; code decides if they hold."""
        from . import contracts as K
        from . import fuzz as F
        from .adapters.python import top_functions
        js = self.adapter.name == "javascript"
        parsed: list[K.Contract] = []
        rejected: list[str] = []
        for item in list(raw or [])[:limit]:
            if js and isinstance(item, dict):       # JavaScript literals (null, true, {key: v}) -> parseable form
                item = {**item, "call": K.js_to_py(str(item.get("call", ""))),
                        "expect": K.js_to_py(str(item.get("expect", "same_as_base") or "same_as_base"))}
            try:
                c = item if isinstance(item, K.Contract) else K.parse(item)
                if js and (c.kwargs_src or c.fuzz_kwargs):
                    raise K.ContractError("JavaScript calls take positional arguments only")
                parsed.append(c)
            except K.ContractError as exc:
                rejected.append(str(exc)[:160])
        inputs = {"base": base, "head": head, "source": source, "rejected": rejected,
                  "contracts": [{"call": c.call, "expect": c.expect} for c in parsed], **(meta or {})}
        if self.adapter.name not in ("python", "javascript"):
            return self._record(EvidenceKind.CHECK_CONTRACTS, inputs, {"contracts": []}, valid=False,
                                reason="contracts are supported for Python and JavaScript/TypeScript repositories")
        if not parsed:
            return self._record(EvidenceKind.CHECK_CONTRACTS, inputs, {"contracts": []}, valid=False,
                                reason="no valid contract: " + "; ".join(rejected[:3]))
        outputs: dict[str, Any] = {}
        with ExitStack() as stack:
            wts = {"base": stack.enter_context(gitops.worktree(self.repo, base)),
                   "head": stack.enter_context(gitops.worktree(self.repo, head))}
            if js:
                from .adapters.js import top_functions as js_top
                exported = js_top(wts["head"]) | js_top(wts["base"])
                funcs = {k.replace("::", "\x00") for k in exported}
                changed = set(self.changed_source_lines(base, head))
            else:
                funcs = top_functions(wts["head"]) | top_functions(wts["base"])
                changed = {f[:-3].replace("/", ".") for f in self.changed_source_lines(base, head) if f.endswith(".py")}
            allowed: list[K.Contract] = []
            for c in parsed:
                if js:      # module = the file that exports the function ("calc" or "src.calc" picks a file)
                    files = sorted((k.split("\x00")[0] for k in funcs if k.split("\x00")[1] == c.func),
                                   key=lambda f: (f not in changed, f))
                    if c.module:
                        want = c.module.replace(".", "/")
                        files = [f for f in files if f.rsplit(".", 1)[0].endswith(want)] or files
                    c.module = files[0] if files else ""
                    if not c.module:
                        rejected.append(f"{c.call[:60]}: only functions exported by this repository can be called")
                        continue
                    allowed.append(c)
                    continue
                if not c.module:   # bare name: find the module that defines it, changed files first
                    found = sorted((k.rsplit(".", 1)[0] for k in funcs if k.rsplit(".", 1)[1] == c.func),
                                   key=lambda m: (m not in changed, m))
                    c.module = found[0] if found else ""
                if f"{c.module}.{c.func}" not in funcs:   # only the repository's own functions, never os/subprocess
                    rejected.append(f"{c.call[:60]}: only module-level functions defined in this repository can be called")
                    continue
                allowed.append(c)
            parsed = allowed
            fuzzed = [c for c in parsed if c.fuzz]
            for extra in fuzzed[F.MAX_FUZZ_PER_CALL:]:
                rejected.append(f"{extra.call[:60]}: at most {F.MAX_FUZZ_PER_CALL} fuzzed contracts per call")
            fuzzed = fuzzed[:F.MAX_FUZZ_PER_CALL]
            plain = [c for c in parsed if not c.fuzz]
            parsed = plain + fuzzed
            inputs["rejected"] = rejected
            if not parsed:
                return self._record(EvidenceKind.CHECK_CONTRACTS, inputs, {"contracts": []}, valid=False,
                                    reason="no valid contract: " + "; ".join(rejected[:3]))
            for side, wt in wts.items():
                install_error = self._prepare(wt)
                if install_error:
                    return self._record(EvidenceKind.CHECK_CONTRACTS, inputs, {"contracts": []}, install_error,
                                        valid=False, reason="dependency install failed")

            def run_batch(batch: list) -> tuple[list, list] | None:
                if js:
                    from .adapters.js import node_flags
                    script, name = K.js_script_for(batch), ".verdict_contracts.mjs"
                    cmd = [getattr(self.adapter, "node", "node"), *node_flags([c.module for c in batch]), name]
                else:
                    script, name = K.script_for(batch), ".verdict_contracts.py"
                    cmd = [self.adapter.python, name]
                got: dict[str, list[dict] | None] = {}
                for side, wt in wts.items():
                    with open(os.path.join(wt, name), "w", encoding="utf-8") as fh:
                        fh.write(script)
                    env = getattr(self.adapter, "sandbox_env", lambda: {})() if self.in_container else None
                    res = self.sandbox.run(cmd, cwd=wt, env=env, network=False, timeout_s=90)
                    outputs[side] = res.output[-600:]
                    got[side] = None if (res.timed_out or res.stopped) else K.read_output(res.output, len(batch))
                if got["base"] is None or got["head"] is None:
                    return None
                return got["base"], got["head"]

            # one batch: the plain contracts plus every generated input of every fuzzed contract
            expanded: list[tuple[int, Any, list, dict]] = []
            for i, c in enumerate(fuzzed):
                for args, kwargs in F.samples(c.fuzz_args, c.fuzz_kwargs, F.seed_for(c.call, c.expect), c.runs):
                    expanded.append((i, K.instance(c, args, kwargs), args, kwargs))
            first = run_batch(plain + [e[1] for e in expanded])
            if first is None:
                return self._record(EvidenceKind.CHECK_CONTRACTS, inputs, {"contracts": []},
                                    "\n".join(f"[{k}] {v}" for k, v in outputs.items()), valid=False,
                                    reason="contracts did not finish (crash, timeout or stop)")
            b_all, h_all = first
            rows = K.rows_for(plain, b_all[:len(plain)], h_all[:len(plain)])
            # a call whose result moves between two runs of the SAME code (time, random, ids) proves nothing:
            # code-chosen inputs (stable=True) are all re-run; for any other source, every row that shows a
            # change is re-run once before it may count as proof
            recheck = [i for i, row in enumerate(rows[:len(plain)]) if stable or row.get("changed")]
            if recheck:
                again = run_batch([plain[i] for i in recheck])
                for j, i in enumerate(recheck):
                    if again is None or not K.same(b_all[i], again[0][j]) or not K.same(h_all[i], again[1][j]):
                        rows[i]["ran"], rows[i]["nondeterministic"] = False, True
                        rows[i].pop("changed", None)
            for i, c in enumerate(fuzzed):
                idx = [n for n, e in enumerate(expanded) if e[0] == i]
                bad = [n for n in idx if K.fails(c, b_all[len(plain) + n], h_all[len(plain) + n])]
                ran = [n for n in idx if b_all[len(plain) + n].get("status") != "import_error"]
                info = {"template": c.call, "runs": len(idx), "differing": len(bad)}
                if not bad:
                    base_errs = [b_all[len(plain) + n].get("value") for n in ran
                                 if b_all[len(plain) + n].get("status") == "raised"]
                    head_txt = ("no difference on any input" if c.expect == "same_as_base" else "held on every input")
                    if c.expect == "same_as_base" and ran and len(base_errs) == len(ran):
                        head_txt = f"not comparable: base raised {base_errs[0]} on every input"
                    rows.append({"call": c.call, "expect": c.expect, "ran": bool(ran),
                                 "base": f"{len(ran)} generated inputs", "head": head_txt,
                                 "holds_base": True, "holds_head": True, "changed": False,
                                 "head_error": None, "base_error": None, "fuzz": info})
                    continue
                best = min(bad, key=lambda n: len(expanded[n][1].call))
                cur_args, cur_kwargs = expanded[best][2], expanded[best][3]
                cur_row = K.rows_for([expanded[best][1]], [b_all[len(plain) + best]], [h_all[len(plain) + best]])[0]
                info["first_example"] = expanded[best][1].call
                for _ in range(5):                       # shrink to the smallest input that still shows it
                    cands = F.shrink_candidates(cur_args, cur_kwargs)
                    if not cands:
                        break
                    batch = [K.instance(c, a, k) for a, k in cands]
                    got = run_batch(batch)
                    if got is None:
                        break
                    hits = [j for j in range(len(batch)) if K.fails(c, got[0][j], got[1][j])
                            and len(batch[j].call) < len(K.instance(c, cur_args, cur_kwargs).call)]
                    if not hits:
                        break
                    j = min(hits, key=lambda j: len(batch[j].call))
                    cur_args, cur_kwargs = cands[j]
                    cur_row = K.rows_for([batch[j]], [got[0][j]], [got[1][j]])[0]
                cur_row["fuzz"] = info
                rows.append(cur_row)
        inputs["contracts"] = [{"call": c.call, "expect": c.expect, "module": c.module} for c in parsed]
        if js:          # show calls the way a JavaScript developer writes them (null, true, false)
            for x in rows:
                x["call"] = K.py_to_js(x["call"])
                if isinstance(x.get("fuzz"), dict) and x["fuzz"].get("first_example"):
                    x["fuzz"]["first_example"] = K.py_to_js(x["fuzz"]["first_example"])
        result = K.summarize(rows)
        if js:
            result["language"] = "javascript"
        ran = result["ran"] > 0 or result.get("head_only", 0) > 0   # a function new in the PR runs on head only
        return self._record(EvidenceKind.CHECK_CONTRACTS, inputs, result, valid=ran,
                            reason=None if ran else "no contract could import its function")

    def merge_check(self, a: str, b: str, tip: str | None = None) -> Evidence:
        """Do two changes break only when merged? Tests run on A, on B and on A merged with B (a local merge
        commit, nothing pushed). A semantic conflict = tests that pass on both alone and fail, twice, merged.
        With `tip` (today's base branch), A and B are each first brought up to date with it, so failures that
        come from the base branch having moved on are not blamed on the other change."""
        inputs = {"a": a, "b": b, "tip": tip}

        def current(x: str) -> tuple[str | None, list[str]]:
            if not tip or gitops.is_ancestor(self.repo, tip, x):
                return x, []
            return gitops.merge_commit(self.repo, x, tip)
        a0, b0 = a, b
        a, ca = current(a)
        b, cb = current(b) if a else (None, [])
        updated = {"a": bool(a) and a != a0, "b": bool(b) and b != b0}
        if a is None or b is None:
            return self._record(EvidenceKind.MERGE_CHECK, inputs, {"textual_conflict": True, "with_base": True,
                                                                   "conflicts": (ca or cb)[:10],
                                                                   "semantic_conflict": False, "new_failures": []})
        merged, conflicts = gitops.merge_commit(self.repo, a, b)
        if merged is None:
            return self._record(EvidenceKind.MERGE_CHECK, inputs, {"textual_conflict": True,
                                                                   "conflicts": conflicts[:10],
                                                                   "semantic_conflict": False, "new_failures": []})
        runs, out = {}, []
        for side, ref in (("a", a), ("b", b), ("merged", merged)):
            with gitops.worktree(self.repo, ref) as wt:
                runs[side] = self._run(wt, None, None)
                if side == "merged":
                    fails = {k for k, v in runs[side].tests.items() if v != "pass"}
                    known = {k for s2 in ("a", "b") for k, v in runs[s2].tests.items() if v != "pass"}
                    new = fails - known
                    if new:                  # not flaky: the new failures must fail again on a second run
                        again = self._run(wt, None, None)
                        new = {k for k in new if again.tests.get(k, "pass") != "pass"}
                    runs["new"] = sorted(new)
            out.append(f"--- {side} ---\n{runs[side].output[-500:]}")
        ok = all(runs[s].status != "error" or runs[s].ran > 0 for s in ("a", "b", "merged"))
        result = {"textual_conflict": False, "merged": merged, "updated": updated,
                  "a": {"status": runs["a"].status, "passed": runs["a"].passed, "failed": runs["a"].failed},
                  "b": {"status": runs["b"].status, "passed": runs["b"].passed, "failed": runs["b"].failed},
                  "merged_run": {"status": runs["merged"].status, "passed": runs["merged"].passed,
                                 "failed": runs["merged"].failed},
                  "new_failures": runs["new"][:20], "semantic_conflict": bool(runs["new"]) and ok,
                  "first_failure": self._first_message(runs["merged"])[:300] if runs["new"] else ""}
        return self._record(EvidenceKind.MERGE_CHECK, inputs, result, "\n".join(out), valid=ok,
                            reason=None if ok else "the tests could not run on one of the versions")

    def divergence(self, base: str, head: str, call: str, module: str | None = None) -> Evidence:
        """Run one call line by line on base and head; report the first step where their states differ."""
        from . import contracts as K
        from . import divergence as D
        from .adapters.python import top_functions
        inputs = {"base": base, "head": head, "call": call, "module": module}
        if self.adapter.name != "python":
            return self._record(EvidenceKind.DIVERGENCE, inputs, {}, valid=False,
                                reason="line-by-line tracing supports Python repositories")
        try:
            c = K.parse({"call": call, "expect": "same_as_base"})
        except K.ContractError as exc:
            return self._record(EvidenceKind.DIVERGENCE, inputs, {}, valid=False, reason=str(exc)[:160])
        if c.fuzz:
            return self._record(EvidenceKind.DIVERGENCE, inputs, {}, valid=False, reason="trace one concrete call")
        got: dict[str, dict | None] = {}
        output: dict[str, str] = {}
        with ExitStack() as stack:
            wts = {"base": stack.enter_context(gitops.worktree(self.repo, base)),
                   "head": stack.enter_context(gitops.worktree(self.repo, head))}
            funcs = top_functions(wts["head"]) | top_functions(wts["base"])
            mod = module or c.module
            if not mod:      # bare name: the module that defines it, changed files first (as for contracts)
                changed = {f[:-3].replace("/", ".") for f in self.changed_source_lines(base, head) if f.endswith(".py")}
                found = sorted((k.rsplit(".", 1)[0] for k in funcs if k.rsplit(".", 1)[1] == c.func),
                               key=lambda m: (m not in changed, m))
                mod = found[0] if found else ""
            inputs["module"] = mod
            if f"{mod}.{c.func}" not in funcs:
                return self._record(EvidenceKind.DIVERGENCE, inputs, {}, valid=False,
                                    reason="only module-level functions defined in this repository can be traced")
            for side, wt in wts.items():
                install_error = self._prepare(wt)
                if install_error:
                    return self._record(EvidenceKind.DIVERGENCE, inputs, {}, install_error, valid=False,
                                        reason="dependency install failed")
                with open(os.path.join(wt, ".verdict_trace.py"), "w", encoding="utf-8") as fh:
                    fh.write(D.script_for(mod, c.func, c.args_src, c.kwargs_src))
                env = getattr(self.adapter, "sandbox_env", lambda: {})() if self.in_container else None
                res = self.sandbox.run([self.adapter.python, ".verdict_trace.py"], cwd=wt, env=env, network=False,
                                       timeout_s=60)
                output[side] = res.output[-400:]
                got[side] = None if (res.timed_out or res.stopped) else D.read(res.output)
        if not got.get("base") or not got.get("head"):
            return self._record(EvidenceKind.DIVERGENCE, inputs, {},
                                "\n".join(f"[{k}] {v}" for k, v in output.items()), valid=False,
                                reason="the trace did not finish (crash, timeout or stop)")
        old, new = got["base"], got["head"]
        if "import_error" in (old["result"].get("status"), new["result"].get("status")):
            return self._record(EvidenceKind.DIVERGENCE, inputs, {"old": old["result"], "new": new["result"]},
                                valid=False, reason="the function could not be imported on one side")
        div = D.first_divergence(old["events"], new["events"])
        result = {"call": call, "old": old["result"], "new": new["result"], "diverged": div is not None,
                  "divergence": div, "steps_old": len(old["events"]), "steps_new": len(new["events"]),
                  "truncated": bool(old.get("truncated") or new.get("truncated"))}
        result["where"] = D.where(result)
        return self._record(EvidenceKind.DIVERGENCE, inputs, result)

def _looks_like_test_file(rel: str) -> bool:
    """A Python test module by name (test_x.py, tests_x.py, x_test.py) outside the Verdict and vendored folders."""
    base = rel.rsplit("/", 1)[-1]
    return rel.endswith(".py") and not rel.startswith((".verdict", "build/", "dist/", "venv/", ".venv/")) and \
        (base.startswith(("test_", "tests_")) or base.endswith("_test.py"))


def _node_id(wt: str, test_id: str) -> str | None:
    """'pkg.tests.test_x::TestC::test_y' (junit classname::name) -> 'pkg/tests/test_x.py::TestC::test_y'."""
    cls, _, name = test_id.partition("::")
    if not cls or not name:
        return None
    parts = cls.split(".")
    for i in range(len(parts), 0, -1):
        rel = "/".join(parts[:i]) + ".py"
        if os.path.isfile(os.path.join(wt, rel)):
            return "::".join([rel, *parts[i:], name])
    return None


def _near_tests(wt: str, changed: list[str], limit: int = 12) -> list[str]:
    """Test files that import one of the changed Python modules (or are named after one), nearest first."""
    mods = []
    for f in changed:
        if not f.endswith(".py") or _looks_like_test_file(f):
            continue
        dotted = f[:-3].replace("/", ".")
        if dotted.endswith(".__init__"):
            dotted = dotted[:-9]
        stem = dotted.rsplit(".", 1)[-1]
        mods.append((dotted, stem))
    if not mods:
        return []
    scored = []
    for rel in _files(wt, _looks_like_test_file):
        try:
            with open(os.path.join(wt, rel), encoding="utf-8", errors="replace") as fh:
                text = fh.read(200_000)
        except OSError:
            continue
        name = rel.rsplit("/", 1)[-1][:-3]
        score = 0
        for dotted, stem in mods:
            hit = re.search(rf"\b(from|import)\s+{re.escape(dotted)}\b", text) is not None
            if not hit and "." in dotted:
                pkg = re.escape(dotted.rsplit(".", 1)[0])
                hit = re.search(rf"\bfrom\s+{pkg}\s+import\s+[^\n]*\b{re.escape(stem)}\b", text) is not None
            if hit:
                score += 2
            if name in (f"test_{stem}", f"tests_{stem}", f"{stem}_test"):
                score += 3
        if score:
            scored.append((-score, rel))
    return [rel for _, rel in sorted(scored)[:limit]]


def _files(root: str, pred) -> list[str]:
    out = []
    for r, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if not d.startswith(".") and d not in ("node_modules", "__pycache__")]
        for f in files:
            rel = os.path.relpath(os.path.join(r, f), root).replace(os.sep, "/")
            if pred(rel):
                out.append(rel)
    return out
