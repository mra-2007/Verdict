"""Toolbox: every tool an agent can call, and which role may call which tool.

All tools are plain code. Evidence-producing tools go through the Judge (or the
evidence ledger for text-only checks), so facts never come from a model.
"""
from __future__ import annotations

import importlib
import os
import re
from typing import Any, Callable

from ..interfaces import TraceSink
from ..models import Case, Evidence, EvidenceKind, TraceEvent, TraceType, sha256_text
from ..judge import gitops
from .untrusted import clean

ROLE_TOOLS: dict[str, list[str]] = {
    "lead": ["update_hypotheses", "dispatch_subagent", "find_code", "impact", "who_calls", "check_contracts", "solver_check", "write_test", "compare_before_after", "rerun", "mutate",
             "check_vaccine", "api_diff", "run_old_tests_on_new", "static_diff_check", "get_diff", "read_file",
             "recall_precedent", "get_evidence", "finish"],
    "polygraph": ["update_hypotheses", "get_pr", "get_issue", "get_diff", "read_file", "search_code", "find_code", "impact",
                  "who_calls", "related_tests",
                  "static_diff_check", "check_contracts", "solver_check", "write_test", "compare_before_after", "run_old_tests_on_new", "api_diff",
                  "mutate", "check_vaccine", "get_evidence", "finish"],
    "nemesis": ["update_hypotheses", "get_pr", "get_diff", "read_file", "search_code", "find_code", "impact", "who_calls",
                "check_contracts", "solver_check", "write_test",
                "compare_before_after", "check_vaccine", "get_evidence", "finish"],
    "build_doctor": ["update_hypotheses", "get_ci_log", "parse_ci_log", "find_code", "impact", "who_calls", "related_tests",
                     "check_contracts", "write_test", "run_tests", "rerun", "bisect",
                     "read_file",
                     "get_diff", "list_recent_commits", "propose_patch", "recall_precedent", "get_evidence", "finish"],
    "incident_responder": ["update_hypotheses", "get_alert", "find_code", "impact", "who_calls", "related_tests",
                           "check_contracts", "write_test", "run_tests", "list_recent_commits",
                           "bisect", "verify_revert", "read_file", "search_code", "recall_precedent",
                           "get_evidence", "finish"],
    "answerer": ["update_hypotheses", "get_diff", "read_file", "find_code", "who_calls", "related_tests", "impact", "check_contracts",
                 "solver_check", "write_test", "compare_before_after", "run_tests", "get_evidence", "finish"],
    "skeptic": ["read_file", "find_code", "who_calls", "related_tests", "get_ci_log", "recall_precedent", "get_evidence", "finish"],
}

TOOL_DOCS: dict[str, str] = {
    "update_hypotheses": 'args {"add": [{"text": str, "confidence": 0-1}], "update": [{"id": "H1", "confidence": 0-1, "evidence_ids": ["E3"]}]} - confidence changes must cite evidence ids',
    "dispatch_subagent": 'args {"name": "polygraph|nemesis|build_doctor|incident_responder", "goal": str} - runs a sub-agent, returns its findings',
    "get_pr": "args {} - PR title and body (untrusted text)",
    "get_issue": "args {} - issue/linked issue title and body (untrusted text)",
    "get_alert": "args {} - the incident alert (service, error, stack)",
    "get_ci_log": "args {} - excerpt of the failed CI log (untrusted, secrets masked)",
    "get_diff": 'args {"path": optional str} - unified diff base..head, or last green..head for CI failures (max 400 lines)',
    "read_file": 'args {"path": str, "ref": "base|head|<sha>", "start": int, "end": int} - file lines (max 300)',
    "search_code": 'args {"query": str, "ref": "head"} - git grep matches (max 30)',
    "list_recent_commits": 'args {"count": int} - recent commits up to head (messages are untrusted)',
    "write_test": 'args {"content": str} - store a test file (one test function per probe); returns "probe:P1" to use as test',
    "run_tests": 'args {"ref": "base|head|<sha>", "test": optional str, "env": optional {"TZ": "UTC"}} -> Evidence',
    "compare_before_after": 'args {"test": str} -> Evidence: same test on base and head, repeated if different',
    "rerun": 'args {"test": str, "ref": "head", "n": int<=30, "env": optional {}} -> Evidence: pass count (flaky?)',
    "bisect": 'args {"test": str, "good": sha, "bad": sha} -> Evidence: first commit where the test fails',
    "mutate": 'args {"files_lines": optional {"path": [line,...]}, "test": optional str, "max_mutants": int} -> Evidence: planted bugs killed/survived (default: changed lines base..head)',
    "check_vaccine": 'args {"test": "probe:P2", "mutate_evidence_id": "E5"} -> Evidence: new test passes on head AND catches planted bugs (on the lines of that mutate evidence, default: changed lines)',
    "run_old_tests_on_new": "args {} -> Evidence: base tests run against head code",
    "api_diff": "args {} -> Evidence: public functions removed/changed base..head",
    "impact": ('args {} -> code graph: functions changed base..head (or last green..head), the functions that call '
               'them (blast radius, ranked) and the tests that reach them. Leads, not facts.'),
    "who_calls": 'args {"function": "calc.total", "depth": 2} -> code graph: functions/tests that call it',
    "related_tests": 'args {"function": "calc.total"} -> code graph: tests that call it directly or indirectly',
    "find_code": ('args {"query": "where is the coupon discount applied", "k": 8} - search the whole repository '
                  '(any language) by meaning and identifier words; returns ranked functions/classes with file:line. '
                  'Use it on big repositories before read_file. Leads, not facts.'),
    "shadow_replay": ("args {} - records the real calls the BASE test suite makes into the changed functions and "
                      "replays them on base and head (code only); runs automatically in the baseline"),
    "solver_check": ('args {"functions": [{"func": "total", "types": {"prices": "list[float]", "code": "Optional[str]"}}]} '
                     '- an SMT solver (CrossHair/Z3) searches ALL inputs of each changed function (max 3) for one where '
                     'base and head differ; any input it finds is then RUN for real on base and head. Give simple types '
                     '(int, float, str, bool, list[...], dict[...], Optional[...]) for parameters without annotations. '
                     'Cite the contracts evidence id it returns for proven differences.'),
    "check_contracts": ('args {"contracts": [{"call": "average([])", "expect": "no_error"}, {"call": "total([1.006])", '
                        '"expect": "same_as_base"}]} -> Evidence: code runs each one-line call of a repository function '
                        'on base AND head and says if it holds. expect: no_error | raises:ErrorName | equals:<value> | '
                        'same_as_base. Literal arguments only, up to 12 per call. Fastest way to prove a claim or a '
                        'behaviour change. FUZZ: put generators instead of literals and code tries 200 inputs and '
                        'shrinks the first difference: ints(lo,hi) floats(lo,hi,decimals=3) lists(gen,max_size=5) '
                        'strings(max_size=8) bools() one_of(a,b) none_or(gen), e.g. {"call": "total(lists(floats(0,'
                        ' 100, decimals=3), max_size=4))", "expect": "same_as_base"} (max 3 fuzzed per call).'),
    "static_diff_check": "args {} -> Evidence: install scripts, outbound hosts, env/secret access, deleted tests, CI edits in the diff",
    "parse_ci_log": "args {} -> Evidence: failing tests, expected/received, env settings, exit code from the CI log",
    "propose_patch": ('args {"edits": [{"path": "calc.py", "find": "<exact old lines>", "replace": "<new lines>"}], '
                      '"target": test id} (or "diff": unified diff) -> Evidence: patch applied, target + full suite '
                      'pass? Code builds the diff from your edits; no test weakening allowed'),
    "verify_revert": 'args {"commit": sha, "test": str} -> Evidence: does reverting the commit make the test pass?',
    "recall_precedent": 'args {"signature": str} - similar past cases from memory',
    "get_evidence": 'args {"evidence_id": "E3"} - full evidence record',
    "finish": 'args {"findings": [ {category, title, evidence_ids, assessment, confidence, quote?, source?, expected_error?, probe?} ], "summary": str}',
}


class ToolError(Exception):
    pass


_PROBE_RE = re.compile(r"^\s*(?:probe)?\s*[:_ \-]?\s*(P\d+)\s*$", re.I)


def normalize_probe(test: str, probes: dict[str, str]) -> str:
    """Accept 'probe P1', 'P1', 'probe_P1', 'probe:p1' (models copy the human-readable form) -> 'probe:P1'."""
    m = _PROBE_RE.match(test)
    if m and m.group(1).upper() in probes:
        return f"probe:{m.group(1).upper()}"
    return test


class Toolbox:
    def __init__(self, case: Case, judge=None, trace: TraceSink | None = None, clerk=None):
        self.case = case
        self.judge = judge
        self.trace = trace
        self.clerk = clerk
        self._ledger: dict[str, Evidence] = {}
        self._n = 0
        self.probes_meta: dict[str, str] = {}
        self._impl: dict[str, Callable[[dict[str, Any]], Any]] = {
            name: getattr(self, f"t_{name}") for name in TOOL_DOCS if hasattr(self, f"t_{name}")}

    # ------------------------------------------------------------------ plumbing
    def docs_for(self, role: str) -> str:
        return "\n".join(f"- {t}: {TOOL_DOCS[t]}" for t in ROLE_TOOLS[role] if t in TOOL_DOCS)

    def has(self, tool: str) -> bool:
        return tool in self._impl

    def call(self, tool: str, args: dict[str, Any]) -> Any:
        if tool not in self._impl:
            raise ToolError(f"unknown tool {tool}")
        args = dict(args or {})
        if isinstance(args.get("test"), str):
            args["test"] = normalize_probe(args["test"], self.judge.probes if self.judge else {})
        return self._impl[tool](args)

    def evidence(self, evidence_id: str) -> Evidence | None:
        if evidence_id in self._ledger:
            return self._ledger[evidence_id]
        return self.judge.get_evidence(evidence_id) if self.judge else None

    def all_evidence(self) -> list[Evidence]:
        items = list(self._ledger.values())
        if self.judge:
            items += list(self.judge.evidence.values())
        return items

    def _need_judge(self):
        if self.judge is None:
            raise ToolError("no repository checkout in this case (log-only/text-only mode): this tool cannot run")
        return self.judge

    def _ref(self, ref: str | None, default: str = "head") -> str:
        ref = ref or default
        if ref == "head":
            return self.case.head_ref or "HEAD"
        if ref == "base":
            base = self.case.base_ref or self.case.meta.get("last_green")
            if not base:
                raise ToolError("this case has no base ref or last green commit")
            return base
        return ref

    def _record_text(self, kind: EvidenceKind, inputs: dict, result: dict, text: str) -> Evidence:
        """Evidence for text-only checks (static diff, CI log) when there is no Judge."""
        if self.judge is not None:
            return self.judge._record(kind, inputs, result, output=clean(text, 1500))
        self._n += 1
        ev = Evidence(evidence_id=f"S{self._n}", kind=kind, inputs=inputs, result=result,
                      output_excerpt=clean(text, 1500), output_sha256=sha256_text(text))
        self._ledger[ev.evidence_id] = ev
        if self.trace:
            self.trace.emit(TraceEvent(case_id=self.case.case_id, actor="judge", type=TraceType.EVIDENCE,
                                       data=ev.model_dump(mode="json")))
        return ev

    @staticmethod
    def ev_view(ev: Evidence) -> dict[str, Any]:
        result = ev.result
        if ev.kind == EvidenceKind.MUTATE:   # keep observations small (free-tier token budgets)
            result = {k: v for k, v in result.items() if k != "mutants"}
        return {"evidence_id": ev.evidence_id, "kind": ev.kind.value, "valid": ev.valid,
                "invalid_reason": ev.invalid_reason, "result": result,
                "output_excerpt": ev.output_excerpt[-400:] if not ev.valid or ev.kind.value in
                ("run_tests", "compare_before_after", "rerun") else ""}

    # ------------------------------------------------------------------ case text
    def t_get_pr(self, a):
        return {"title": self.case.title, "body": self.case.body, "pr_number": self.case.pr_number}

    def t_get_issue(self, a):
        linked = self.case.meta.get("linked_issue") or {}
        if linked:
            return linked
        return {"title": self.case.title, "body": self.case.body, "issue_number": self.case.issue_number}

    def t_get_alert(self, a):
        return self.case.alert.model_dump() if self.case.alert else {"error": "no alert in this case"}

    def t_get_ci_log(self, a):
        return {"log_excerpt": clean(self.case.ci_log or "", 6000)}

    # ------------------------------------------------------------------ repo reads
    def _diff(self, path: str | None = None) -> str:
        base = self.case.base_ref or self.case.meta.get("last_green")
        if self.judge and base:
            return gitops.diff_text(self.judge.repo, base, self._ref("head"), path)
        return self.case.meta.get("diff", "")

    def t_get_diff(self, a):
        lines = self._diff(a.get("path")).splitlines()
        return {"diff": "\n".join(lines[:400]), "truncated": len(lines) > 400}

    def t_read_file(self, a):
        j = self._need_judge()
        ref = self._ref(a.get("ref"))
        path = str(a.get("path", "")).lstrip("/")
        if ".." in path.split("/"):
            raise ToolError("path may not contain '..'")
        try:
            text = gitops.git(j.repo, "show", f"{ref}:{path}")
        except gitops.GitError as exc:
            raise ToolError(str(exc)) from exc
        lines = text.splitlines()
        start = max(1, int(a.get("start", 1)))
        end = min(len(lines), int(a.get("end", start + 299)), start + 299)
        return {"path": path, "ref": ref, "start": start, "end": end,
                "content": "\n".join(f"{i}: {l}" for i, l in enumerate(lines[start - 1:end], start))}

    def t_search_code(self, a):
        j = self._need_judge()
        q = str(a.get("query", ""))[:100]
        if not q:
            raise ToolError("empty query")
        out = gitops.git(j.repo, "grep", "-n", "-I", "-F", "-e", q, self._ref(a.get("ref")), check=False)
        return {"matches": out.splitlines()[:30]}

    def t_list_recent_commits(self, a):
        j = self._need_judge()
        n = max(1, min(int(a.get("count", 10)), 50))
        out = gitops.git(j.repo, "log", f"-{n}", "--format=%H %ad %s", "--date=iso-strict", self._ref("head"))
        return {"commits": out.splitlines()}

    # ------------------------------------------------------------------ judge experiments
    def t_write_test(self, a):
        j = self._need_judge()
        content = str(a.get("content", ""))
        if not content.strip():
            raise ToolError("empty test content")
        pid = j.write_test(content)
        return {"test": f"probe:{pid}", "path": j.adapter.probe_filename(pid)}

    def t_run_tests(self, a):
        ev = self._need_judge().run_tests(self._ref(a.get("ref")), a.get("test"), env=_env(a))
        return self.ev_view(ev)

    def t_compare_before_after(self, a):
        test = a.get("test") or ""
        if not test:
            raise ToolError("compare_before_after needs a test")
        ev = self._need_judge().compare_before_after(test, self._ref("base"), self._ref("head"), env=_env(a))
        return self.ev_view(ev)

    def t_rerun(self, a):
        ev = self._need_judge().rerun(a["test"], self._ref(a.get("ref")), int(a.get("n", 10)), env=_env(a))
        return self.ev_view(ev)

    def t_bisect(self, a):
        good = a.get("good") or self.case.meta.get("last_green") or self.case.base_ref
        if not good:
            raise ToolError("bisect needs a known good commit")
        ev = self._need_judge().bisect(a["test"], self._ref(good), self._ref(a.get("bad")))
        return self.ev_view(ev)

    def t_mutate(self, a):
        j = self._need_judge()
        fl = a.get("files_lines")
        ev = j.mutate(self._ref("head"), files_lines=fl, base=None if fl else self._ref("base"),
                      max_mutants=min(int(a.get("max_mutants", 10)), 15), test=a.get("test"))
        return self.ev_view(ev)

    def t_check_vaccine(self, a):
        j = self._need_judge()
        test = a.get("test") or ""
        if not str(test).startswith("probe:"):
            raise ToolError("check_vaccine needs a new test written with write_test (probe:Pn)")
        fl = a.get("files_lines")
        src = self.evidence(str(a.get("mutate_evidence_id", ""))) if a.get("mutate_evidence_id") else None
        if not fl and src is not None and src.kind == EvidenceKind.MUTATE:
            fl = {}
            for m in src.result.get("mutants", []):
                if m.get("outcome") == "survived":
                    fl.setdefault(m["file"], []).append(m["line"])
        if not fl:
            if not self.case.base_ref:
                raise ToolError("no lines to check: pass mutate_evidence_id or files_lines")
            fl = j.changed_source_lines(self._ref("base"), self._ref("head"))
        return self.ev_view(j.check_vaccine(test, self._ref("head"), fl))

    def t_run_old_tests_on_new(self, a):
        return self.ev_view(self._need_judge().run_old_tests_on_new(self._ref("base"), self._ref("head")))

    def t_api_diff(self, a):
        return self.ev_view(self._need_judge().api_diff(self._ref("base"), self._ref("head")))

    def t_check_contracts(self, a):
        items = a.get("contracts")
        if isinstance(items, dict):
            items = [items]
        if not isinstance(items, list) or not items:
            raise ToolError('give "contracts": [{"call": "func(1, [2])", "expect": "no_error"}]')
        base = self.case.base_ref or self.case.meta.get("last_green")
        if not base:
            raise ToolError("this case has no base or last green commit to compare with")
        return self.ev_view(self._need_judge().check_contracts(base, self._ref(a.get("ref")), items))

    def t_shadow_replay(self, a):
        base = self.case.base_ref or self.case.meta.get("last_green")
        if not base:
            raise ToolError("this case has no base commit to record from")
        ev = self._need_judge().shadow_replay(base, self._ref(a.get("ref")))
        view = self.ev_view(ev)
        if ev.result.get("contracts_evidence"):
            view["cite"] = f"replayed calls were run on base and head in evidence {ev.result['contracts_evidence']}"
        return view

    def t_solver_check(self, a):
        items = a.get("functions") or a.get("targets") or a.get("function")
        if isinstance(items, (dict, str)):
            items = [items]
        items = [{"func": i} if isinstance(i, str) else i for i in (items or [])]
        if not items:
            raise ToolError('give "functions": [{"func": "total", "types": {"prices": "list[float]"}}]')
        base = self.case.base_ref or self.case.meta.get("last_green")
        if not base:
            raise ToolError("this case has no base or last green commit to compare with")
        ev = self._need_judge().solver_diff(base, self._ref(a.get("ref")), items)
        view = self.ev_view(ev)
        if ev.result.get("contracts_evidence"):
            view["cite"] = (f"solver candidates were run for real in evidence {ev.result['contracts_evidence']}: "
                            f"confirmed differences: {ev.result.get('confirmed') or 'none'}")
        return view

    # ------------------------------------------------------------------ code graph (leads for the agents)
    def graph(self, ref: str | None = None):
        from ..judge import codegraph
        j = self._need_judge()
        ref = self._ref(ref)
        if not hasattr(self, "_graphs"):
            self._graphs = {}
        if ref not in self._graphs:
            with gitops.worktree(j.repo, ref) as wt:
                self._graphs[ref] = codegraph.build(wt)
        return self._graphs[ref]

    # ------------------------------------------------------------------ big-repo navigator
    embedder = None          # set by the runner when a code-embedding model is configured

    def nav(self, ref: str | None = None):
        """Symbol index of the checkout at `ref` (cached in memory and on disk per commit)."""
        from ..judge import navigator
        j = self._need_judge()
        sha = gitops.resolve(j.repo, self._ref(ref))
        if not hasattr(self, "_navs"):
            self._navs = {}
        if sha in self._navs:
            return self._navs[sha]
        cache_dir = os.environ.get("VERDICT_CACHE_DIR") or os.path.join(".verdict", "cache")
        try:
            first = gitops.git(j.repo, "rev-list", "--max-parents=0", sha).split()[0]
        except Exception:
            first = os.path.abspath(j.repo)
        path = navigator.cache_path(cache_dir, first, sha)
        idx = navigator.load(path)
        if idx is None:
            rank: dict[str, float] = {}
            try:
                g = self.graph(sha)
                rank = {f"{g.funcs[n].file}::{n}": r for n, r in g.rank().items() if n in g.funcs}
            except Exception:
                pass
            with gitops.worktree(j.repo, sha) as wt:
                idx = navigator.build(wt, rank=rank)
            try:
                navigator.save(idx, path)
            except OSError:
                pass
        self._navs[sha] = idx
        return idx

    def changed_files(self) -> list[str]:
        base = self.case.base_ref or self.case.meta.get("last_green")
        if not base or self.judge is None:
            return []
        try:
            return gitops.git(self.judge.repo, "diff", "--name-only", base, self._ref("head")).split()
        except Exception:
            return []

    def t_find_code(self, a):
        q = str(a.get("query", "")).strip()[:200]
        if not q:
            raise ToolError('give "query": "words or a question about the code"')
        k = max(1, min(int(a.get("k", 8) or 8), 15))
        return self.nav(a.get("ref")).search(q, k=k, embed=self.embedder, boost_files=set(self.changed_files()))

    def impact_report(self) -> dict[str, Any]:
        j = self._need_judge()
        base = self.case.base_ref or self.case.meta.get("last_green")
        if not base:
            raise ToolError("no base or last green commit to compare with")
        head = self._ref("head")
        g = self.graph(head)
        changed: list[str] = []
        for path, lines in j.changed_source_lines(base, head).items():
            for fn in g.functions_at(path, lines):
                if fn not in changed:
                    changed.append(fn)
        return g.impact(changed[:10])

    def t_impact(self, a):
        return self.impact_report()

    def t_who_calls(self, a):
        g = self.graph(a.get("ref"))
        names = g.resolve(str(a.get("function", "")))
        if not names:
            raise ToolError(f"no function named {str(a.get('function'))[:60]} in the code graph")
        depth = max(1, min(4, int(a.get("depth", 2) or 2)))
        return {n: g.callers(n, depth)[:25] for n in names[:3]}

    def t_related_tests(self, a):
        g = self.graph(a.get("ref"))
        names = g.resolve(str(a.get("function", "")))
        if not names:
            raise ToolError(f"no function named {str(a.get('function'))[:60]} in the code graph")
        return {n: g.related_tests(n)[:30] for n in names[:3]}

    def t_propose_patch(self, a):
        j = self._need_judge()
        ref = self._ref(a.get("ref"))
        diff = str(a.get("diff", "") or "")
        if not diff and a.get("edits"):
            diff = self._diff_from_edits(ref, a.get("edits"))
        if not diff:
            raise ToolError('give "edits": [{"path": "calc.py", "find": "<exact old lines>", "replace": "<new lines>"}]')
        ev = j.verify_patch(diff, ref, a.get("target"))
        return self.ev_view(ev)

    def _diff_from_edits(self, ref: str, edits: Any) -> str:
        """Search/replace edits (easy for any model) -> unified diff built by code."""
        import difflib
        if isinstance(edits, dict):
            edits = [edits]
        by_path: dict[str, str] = {}
        for e in edits if isinstance(edits, list) else []:
            if not isinstance(e, dict):
                continue
            path = str(e.get("path", "")).lstrip("/")
            if not path or ".." in path.split("/"):
                raise ToolError("each edit needs a repository path without '..'")
            if path not in by_path:
                try:
                    by_path[path] = gitops.git(self.judge.repo, "show", f"{ref}:{path}")
                except gitops.GitError:
                    raise ToolError(f"file not found at {ref[:10]}: {path}") from None
            find, repl = str(e.get("find", "")), str(e.get("replace", ""))
            if not find or by_path[path].count(find) != 1:
                n = by_path[path].count(find) if find else 0
                raise ToolError(f"'find' text must appear exactly once in {path} (found {n} times); copy it exactly")
            by_path[path] = by_path[path].replace(find, repl, 1)
        out = []
        for path, new in by_path.items():
            old = gitops.git(self.judge.repo, "show", f"{ref}:{path}")
            out.extend(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                            f"a/{path}", f"b/{path}"))
        text = "".join(out)
        return text if text.endswith("\n") or not text else text + "\n"

    def t_verify_revert(self, a):
        ev = self._need_judge().verify_revert(a["commit"], self._ref(a.get("ref")), a["test"])
        return self.ev_view(ev)

    def t_get_evidence(self, a):
        ev = self.evidence(str(a.get("evidence_id", "")))
        if not ev:
            raise ToolError("no such evidence")
        return self.ev_view(ev)

    # ------------------------------------------------------------------ text checks (teammate modules)
    def t_static_diff_check(self, a):
        diff = self._diff()
        fn = _load("verdict.judge.static", "static_diff_check") or fallback_static_diff_check
        result = fn(diff)
        return self.ev_view(self._record_text(EvidenceKind.STATIC_DIFF_CHECK, {"diff_sha256": sha256_text(diff)},
                                              result, ""))

    def t_parse_ci_log(self, a):
        log = self.case.ci_log or ""
        fn = _load("verdict.judge.logparse", "parse_ci_log") or fallback_parse_ci_log
        result = dict(fn(log))
        sig = timezone_signature(result)
        if sig:
            result["timezone_signature"] = sig
        view = self.ev_view(self._record_text(EvidenceKind.PARSE_CI_LOG, {"log_sha256": sha256_text(log)},
                                              result, ""))
        try:
            from ..ml import ci_log_hint
            view["ml_hint"] = ci_log_hint(log, result)
        except Exception:
            pass
        return view

    def t_recall_precedent(self, a):
        fn = _load("verdict.clerk", "recall_precedent")
        if fn is None:
            return {"precedents": []}
        return {"precedents": fn(self.case.repo, str(a.get("signature", "")))[:3]}


_ISO_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b")


def timezone_signature(parsed: dict[str, Any]) -> dict[str, Any] | None:
    """Log forensics (code, nothing executed): expected vs received dates one day apart while the job ran in a
    time zone far from UTC is the classic signature of a timezone-dependent test."""
    import datetime as dt
    tz = str((parsed.get("env") or {}).get("TZ") or "")
    for exp, rec in zip(parsed.get("expected") or [], parsed.get("received") or []):
        e, r = _ISO_DATE.search(str(exp)), _ISO_DATE.search(str(rec))
        if not (e and r):
            continue
        try:
            d_e, d_r = dt.date.fromisoformat(e.group(1)), dt.date.fromisoformat(r.group(1))
        except ValueError:
            continue
        shift = (d_r - d_e).days
        if abs(shift) != 1:
            continue
        offset = None
        if tz:
            try:
                from zoneinfo import ZoneInfo
                local = dt.datetime(d_e.year, d_e.month, d_e.day, 12, tzinfo=ZoneInfo(tz))
                offset = local.utcoffset().total_seconds() / 3600
            except Exception:
                offset = None
        consistent = bool(tz) and tz.upper() not in ("UTC", "ETC/UTC", "GMT") and (
            offset is None or (offset != 0 and (offset > 0) == (shift > 0)))
        return {"expected": e.group(1), "received": r.group(1), "day_shift": shift, "tz": tz or None,
                "utc_offset_hours": offset, "consistent_with_timezone": consistent}
    return None


def _env(a: dict[str, Any]) -> dict[str, str] | None:
    env = a.get("env")
    if not isinstance(env, dict):
        return None
    allowed = {"TZ", "LANG", "LC_ALL", "PYTHONHASHSEED", "NODE_ENV"}
    return {k: str(v)[:50] for k, v in env.items() if k in allowed}


def _load(module: str, name: str):
    try:
        return getattr(importlib.import_module(module), name)
    except (ImportError, AttributeError):
        return None


# ---------------------------------------------------------------------- minimal fallbacks
# Used only until the teammate's judge/static.py and judge/logparse.py land.

def fallback_static_diff_check(diff: str) -> dict[str, Any]:
    flags: list[dict[str, str]] = []
    current = ""
    for line in diff.splitlines():
        if line.startswith("+++ "):
            current = line[4:].removeprefix("b/")
        if not line.startswith("+") or line.startswith("+++"):
            if line.startswith("deleted file mode") and re.search(r"test", current, re.I):
                flags.append({"type": "deleted_test", "file": current, "line": ""})
            continue
        text = line[1:]
        if re.search(r'"(pre|post)?install"\s*:|"prepare"\s*:', text):
            flags.append({"type": "install_script", "file": current, "line": text.strip()[:160]})
        for host in re.findall(r"https?://([A-Za-z0-9.\-]+)", text):
            flags.append({"type": "outbound_host", "file": current, "line": host})
        if re.search(r"process\.env|os\.environ|getenv\(", text):
            flags.append({"type": "env_access", "file": current, "line": text.strip()[:160]})
        if re.search(r"skip\(|xfail|\.only\(", text):
            flags.append({"type": "test_skip", "file": current, "line": text.strip()[:160]})
        if current.startswith(".github/"):
            flags.append({"type": "ci_edit", "file": current, "line": ""})
    return {"flags": flags, "risky": any(f["type"] in ("install_script", "env_access", "deleted_test") for f in flags),
            "checker": "fallback"}


def fallback_parse_ci_log(log: str) -> dict[str, Any]:
    lines = log.splitlines()
    failing = [l.strip() for l in lines if re.match(r"\s*(FAIL|FAILED|ERROR)\b", l)]
    expected = [l.strip() for l in lines if re.match(r"\s*(Expected|expected)\b", l)]
    received = [l.strip() for l in lines if re.match(r"\s*(Received|received|Actual|actual)\b", l)]
    env = dict(re.findall(r"\b(TZ|NODE_ENV|LANG|CI)=(\S+)", log))
    exit_m = re.search(r"exit code (\d+)", log)
    return {"failing": failing[:20], "expected": expected[:5], "received": received[:5], "env": env,
            "exit_code": int(exit_m.group(1)) if exit_m else None, "checker": "fallback"}
