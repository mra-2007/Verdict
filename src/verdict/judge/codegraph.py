"""Code graph (code, no AI): who calls what, what a change reaches, which tests touch it.

Built from the Python AST of one checkout. Used so agents on a big repository look in the right place instead of
reading files at random:

  who_calls("calc.total")      -> functions that call it (and their callers, up to a depth)
  impact(changed functions)    -> everything that can reach the changed code, ranked, plus the tests that do
  related_tests("calc.total")  -> tests that call it directly or through other functions

Names are resolved statically (same module, imports, `self.method`, `module.function`); dynamic calls are not
seen, so results are leads for the agents, never facts in a verdict.
"""
from __future__ import annotations

import ast
import os
from collections import defaultdict, deque
from dataclasses import dataclass, field

SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", ".tox", ".verdict",
             "site-packages"}
MAX_FILES = 10000


def _is_test(rel: str) -> bool:
    base = rel.rsplit("/", 1)[-1]
    return rel.startswith(("tests/", "test/")) or "/tests/" in rel or base.startswith("test_") or \
        base.endswith("_test.py") or base == "conftest.py"


@dataclass
class Func:
    name: str            # module.func or module.Class.method
    file: str
    start: int
    end: int
    is_test: bool


@dataclass
class CodeGraph:
    funcs: dict[str, Func] = field(default_factory=dict)
    calls: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))      # caller -> callees
    called_by: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))  # callee -> callers
    files: int = 0

    # ------------------------------------------------------------------ queries
    def resolve(self, name: str) -> list[str]:
        """Accept 'calc.total', 'total', 'Cart.add' ...; return matching full names (exact match first)."""
        name = name.strip().removesuffix("()")
        if name in self.funcs:
            return [name]
        return sorted(k for k in self.funcs if k.endswith("." + name))

    def callers(self, name: str, depth: int = 2) -> list[dict]:
        out, seen = [], {name}
        frontier = deque([(name, 0)])
        while frontier:
            cur, d = frontier.popleft()
            if d >= depth:
                continue
            for c in sorted(self.called_by.get(cur, ())):
                if c in seen:
                    continue
                seen.add(c)
                f = self.funcs[c]
                out.append({"function": c, "distance": d + 1, "file": f.file, "line": f.start, "is_test": f.is_test})
                frontier.append((c, d + 1))
        return out

    def related_tests(self, name: str, depth: int = 4) -> list[str]:
        return [c["function"] for c in self.callers(name, depth) if c["is_test"]]

    def rank(self) -> dict[str, float]:
        """PageRank on the call graph: functions that many (important) functions depend on score higher."""
        nodes = [n for n, f in self.funcs.items() if not f.is_test]
        if not nodes:
            return {}
        score = {n: 1.0 / len(nodes) for n in nodes}
        for _ in range(20):
            nxt = {n: 0.15 / len(nodes) for n in nodes}
            for n in nodes:
                outs = [c for c in self.calls.get(n, ()) if c in score]
                if not outs:
                    continue
                share = 0.85 * score[n] / len(outs)
                for c in outs:
                    nxt[c] += share
            score = nxt
        return score

    def functions_at(self, file: str, lines: list[int]) -> list[str]:
        hit = []
        for f in self.funcs.values():
            if f.file == file and any(f.start <= ln <= f.end for ln in lines):
                hit.append(f.name)
        # innermost first (a method rather than its class body)
        return sorted(set(hit), key=lambda n: self.funcs[n].end - self.funcs[n].start)

    def impact(self, changed: list[str], depth: int = 3, limit: int = 15) -> dict:
        """Blast radius of a change: callers up to `depth`, ranked by distance then PageRank, and the tests."""
        rank = self.rank()
        reach: dict[str, dict] = {}
        tests: set[str] = set()
        for fn in changed:
            for c in self.callers(fn, depth):
                if c["is_test"]:
                    tests.add(c["function"])
                elif c["function"] not in changed:
                    prev = reach.get(c["function"])
                    if prev is None or c["distance"] < prev["distance"]:
                        reach[c["function"]] = {**c, "via": fn, "importance": round(rank.get(c["function"], 0), 4)}
        ordered = sorted(reach.values(), key=lambda r: (r["distance"], -r["importance"]))
        return {"changed": changed, "callers": ordered[:limit], "more_callers": max(0, len(ordered) - limit),
                "tests": sorted(tests)[:30], "functions_in_repo": len(self.funcs), "files": self.files}


# ---------------------------------------------------------------------- building
class _Visitor(ast.NodeVisitor):
    def __init__(self, module: str, rel: str, is_test: bool, imports: dict[str, str], graph: CodeGraph,
                 pending: list):
        self.module, self.rel, self.is_test, self.imports = module, rel, is_test, imports
        self.graph, self.pending = graph, pending
        self.stack: list[str] = []          # enclosing function full names
        self.cls: list[str] = []

    def visit_ClassDef(self, node: ast.ClassDef):
        self.cls.append(node.name)
        self.generic_visit(node)
        self.cls.pop()

    def _func(self, node):
        prefix = ".".join([self.module] + self.cls)
        name = f"{prefix}.{node.name}"
        self.graph.funcs[name] = Func(name, self.rel, node.lineno, getattr(node, "end_lineno", node.lineno),
                                      self.is_test and node.name.startswith("test"))
        self.stack.append(name)
        self.generic_visit(node)
        self.stack.pop()

    visit_FunctionDef = visit_AsyncFunctionDef = _func

    def visit_Call(self, node: ast.Call):
        if self.stack:
            target = _call_target(node.func)
            if target:
                self.pending.append((self.stack[-1], target, self.module, tuple(self.cls), self.imports))
        self.generic_visit(node)


def _call_target(f: ast.AST) -> str | None:
    parts = []
    while isinstance(f, ast.Attribute):
        parts.insert(0, f.attr)
        f = f.value
    if isinstance(f, ast.Name):
        parts.insert(0, f.id)
        return ".".join(parts)
    return None


def _imports(tree: ast.Module, module: str) -> dict[str, str]:
    """local name -> full dotted name, for `import x as y` and `from x import y as z`."""
    out: dict[str, str] = {}
    pkg = module.rsplit(".", 1)[0] if "." in module else ""
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                out[a.asname or a.name.split(".")[0]] = a.name if a.asname else a.name.split(".")[0]
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                up = module.split(".")[: -node.level] if node.level <= module.count(".") else []
                base = ".".join([p for p in up if p] + ([base] if base else [])) or pkg
            for a in node.names:
                out[a.asname or a.name] = f"{base}.{a.name}" if base else a.name
    return out


def build(repo_path: str) -> CodeGraph:
    g = CodeGraph()
    pending: list = []
    n = 0
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))
        for fn in sorted(files):
            if not fn.endswith(".py") or n >= MAX_FILES:
                continue
            rel = os.path.relpath(os.path.join(root, fn), repo_path).replace(os.sep, "/")
            try:
                with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as fh:
                    tree = ast.parse(fh.read())
            except (SyntaxError, ValueError):
                continue
            n += 1
            module = rel[:-3].replace("/", ".")
            if module.endswith(".__init__"):
                module = module[: -len(".__init__")]
            for prefix in ("src.", "lib."):       # src-layout packages are imported without the prefix
                if module.startswith(prefix):
                    module = module[len(prefix):]
            _Visitor(module, rel, _is_test(rel), _imports(tree, module), g, pending).visit(tree)
    g.files = n
    by_short: dict[str, list[str]] = defaultdict(list)
    for full in g.funcs:
        by_short[full.rsplit(".", 1)[-1]].append(full)
    for caller, target, module, cls, imports in pending:
        for callee in _resolve(target, module, cls, imports, g, by_short):
            if callee != caller:
                g.calls[caller].add(callee)
                g.called_by[callee].add(caller)
    return g


def _resolve(target: str, module: str, cls: tuple, imports: dict[str, str], g: CodeGraph,
             by_short: dict[str, list[str]]) -> list[str]:
    head, _, rest = target.partition(".")
    candidates = []
    if head in ("self", "cls") and rest and cls:
        candidates.append(".".join([module, *cls, rest]))
    if head in imports:
        candidates.append(imports[head] + (f".{rest}" if rest else ""))
    candidates.append(f"{module}.{target}")
    for c in candidates:
        if c in g.funcs:
            return [c]
        if f"{c}.__init__" in g.funcs:          # calling a class runs its __init__
            return [f"{c}.__init__"]
    short = target.rsplit(".", 1)[-1]
    matches = by_short.get(short, [])
    if "." in target and len(matches) == 1 and short not in ("get", "run", "main", "update", "close", "add"):
        return matches                           # obj.method(): unique method name in the repo
    return []
