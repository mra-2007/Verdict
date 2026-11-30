"""Python + pytest adapter (full support)."""
from __future__ import annotations

import ast
import io
import os
import sys
import tokenize
import xml.etree.ElementTree as ET
from dataclasses import dataclass

from .base import Mutant, TestRun

OPERATOR_SWAPS = {
    ">": ">=", ">=": ">", "<": "<=", "<=": "<", "==": "!=", "!=": "==",
    "+": "-", "-": "+", "*": "/", "and": "or", "or": "and", "True": "False", "False": "True",
    "is": "is not", "in": "not in",
}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", "build", "dist", ".tox", ".verdict"}


@dataclass
class PythonAdapter:
    name: str = "python"
    probe_dir: str = "tests"
    python: str = sys.executable

    def detect(self, repo_path: str) -> bool:
        markers = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "pytest.ini")
        return any(os.path.exists(os.path.join(repo_path, m)) for m in markers)

    def install_cmd(self, repo_path: str) -> list[str] | None:
        # Binary-only installs: no setup.py / build hooks from untrusted code run during install.
        req = os.path.join(repo_path, "requirements.txt")
        if os.path.exists(req):
            return [self.python, "-m", "pip", "install", "--only-binary", ":all:", "-r", "requirements.txt"]
        return None

    def sandbox_install_cmd(self, repo_path: str) -> list[str]:
        """Install into ./.verdict-deps inside the container: wheels only, so no package build/install
        scripts from the PR can run. Tests then run with the network switched off."""
        cmd = ["python", "-m", "pip", "install", "--quiet", "--disable-pip-version-check", "--only-binary", ":all:",
               "--target", ".verdict-deps", "pytest", "crosshair-tool"]
        if os.path.exists(os.path.join(repo_path, "requirements.txt")):
            cmd += ["-r", "requirements.txt"]
        return cmd

    def sandbox_env(self) -> dict[str, str]:
        return {"PYTHONPATH": ".verdict-deps:."}

    def test_cmd(self, selector: str | None, report_path: str) -> list[str]:
        cmd = [self.python, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-o", "junit_family=xunit2",
               f"--junitxml={report_path}", "--rootdir=."]
        if isinstance(selector, (list, tuple)):
            cmd.extend(selector)
        elif selector:
            cmd.append(selector)
        return cmd

    def parse(self, exit_code: int, output: str, report_path: str) -> TestRun:
        tests: dict[str, str] = {}
        messages: dict[str, str] = {}
        if os.path.exists(report_path):
            try:
                root = ET.parse(report_path).getroot()
                for case in root.iter("testcase"):
                    tid = f"{case.get('classname', '')}::{case.get('name', '')}"
                    outcome = "pass"
                    for child in case:
                        if child.tag in ("failure", "error"):
                            outcome = "fail" if child.tag == "failure" else "error"
                            msg = (child.get("message") or child.text or "").strip()
                            messages[tid] = msg[:400]
                        elif child.tag == "skipped":
                            outcome = "skip"
                    tests[tid] = outcome
            except ET.ParseError:
                pass
        passed = sum(1 for v in tests.values() if v == "pass")
        failed = sum(1 for v in tests.values() if v == "fail")
        errors = sum(1 for v in tests.values() if v == "error")
        ran = passed + failed + errors
        if exit_code == 0 and ran > 0:
            status = "pass"
        elif exit_code == 1 and failed > 0:
            status = "fail"
        elif exit_code == 1 and errors > 0 and passed + failed == 0:
            status = "error"
        elif exit_code == 1:
            status = "fail"
        else:
            status = "error"      # collection error, no tests, usage error, timeout...
        return TestRun(status=status, exit_code=exit_code, ran=ran, passed=passed, failed=failed,
                       errors=errors, tests=tests, failure_messages=messages, output=output)

    def is_test_file(self, path: str) -> bool:
        base = os.path.basename(path)
        return path.endswith(".py") and (base.startswith(("test_", "tests_")) or base.endswith("_test.py")
                                         or base == "conftest.py")

    def probe_filename(self, probe_id: str) -> str:
        return f"{self.probe_dir}/test_verdict_probe_{probe_id.lower()}.py"

    def mutants(self, source: str, file: str, lines: list[int], limit: int = 10) -> list[Mutant]:
        wanted = set(lines)
        found: list[Mutant] = []
        per_line: dict[int, int] = {}
        try:
            tokens = list(tokenize.generate_tokens(io.StringIO(source).readline))
        except (tokenize.TokenError, IndentationError, SyntaxError):
            return []
        for tok in tokens:
            (row, col), (erow, ecol) = tok.start, tok.end
            if row not in wanted or row != erow or per_line.get(row, 0) >= 3:
                continue
            replacement = None
            if tok.type in (tokenize.OP, tokenize.NAME) and tok.string in OPERATOR_SWAPS:
                replacement = OPERATOR_SWAPS[tok.string]
            elif tok.type == tokenize.NUMBER and tok.string.isdigit() and int(tok.string) < 10_000:
                replacement = str(int(tok.string) + 1)
            if replacement is None:
                continue
            found.append(Mutant(file, row, col, ecol, tok.string, replacement))
            per_line[row] = per_line.get(row, 0) + 1
        # spread across lines: take round-robin by line
        by_line: dict[int, list[Mutant]] = {}
        for m in found:
            by_line.setdefault(m.line, []).append(m)
        ordered: list[Mutant] = []
        while len(ordered) < limit and any(by_line.values()):
            for ln in sorted(by_line):
                if by_line[ln] and len(ordered) < limit:
                    ordered.append(by_line[ln].pop(0))
        return ordered

    def public_api(self, repo_path: str) -> dict[str, str]:
        api: dict[str, str] = {}
        for root, dirs, files in os.walk(repo_path):
            dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
            for fn in files:
                rel = os.path.relpath(os.path.join(root, fn), repo_path).replace(os.sep, "/")
                if not fn.endswith(".py") or self.is_test_file(rel) or rel.startswith("tests/"):
                    continue
                try:
                    with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as fh:
                        tree = ast.parse(fh.read())
                except SyntaxError:
                    continue
                mod = rel[:-3].replace("/", ".")
                for node in tree.body:
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and not node.name.startswith("_"):
                        api[f"{mod}.{node.name}"] = _signature(node)
                    elif isinstance(node, ast.ClassDef) and not node.name.startswith("_"):
                        api[f"{mod}.{node.name}"] = "class"
                        for item in node.body:
                            if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)) and (
                                    not item.name.startswith("_") or item.name == "__init__"):
                                api[f"{mod}.{node.name}.{item.name}"] = _signature(item)
        return api


def top_functions(repo_path: str) -> dict[str, tuple[str, int]]:
    """Module-level functions of non-test files: {"pkg.mod.func": (ast dump, number of required args)}."""
    out: dict[str, tuple[str, int]] = {}
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for fn in files:
            rel = os.path.relpath(os.path.join(root, fn), repo_path).replace(os.sep, "/")
            base = os.path.basename(rel)
            if not fn.endswith(".py") or rel.startswith("tests/") or base.startswith("test_") or base == "conftest.py":
                continue
            try:
                with open(os.path.join(root, fn), encoding="utf-8", errors="replace") as fh:
                    tree = ast.parse(fh.read())
            except SyntaxError:
                continue
            mod = rel[:-3].replace("/", ".")
            if mod.endswith(".__init__"):
                mod = mod[: -len(".__init__")]
            for node in tree.body:
                if isinstance(node, ast.FunctionDef) and not node.name.startswith("_"):
                    a = node.args
                    required = len(a.posonlyargs) + len(a.args) - len(a.defaults)
                    out[f"{mod}.{node.name}"] = (ast.dump(node), required)
    return out


def function_constants(repo_path: str, module: str, func: str, limit: int = 8) -> list[str]:
    """Literal constants written inside a module-level function (strings, numbers), as Python source: the values
    its own code compares with, splits on or formats are the inputs most likely to reach its edge cases."""
    rel = module.replace(".", "/")
    for path in (f"{rel}.py", f"{rel}/__init__.py"):
        full = os.path.join(repo_path, path)
        if os.path.isfile(full):
            break
    else:
        return []
    try:
        with open(full, encoding="utf-8", errors="replace") as fh:
            tree = ast.parse(fh.read())
    except SyntaxError:
        return []
    node = next((n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == func),
                None)
    if node is None:
        return []
    body = node.body[1:] if node.body and isinstance(node.body[0], ast.Expr) and \
        isinstance(getattr(node.body[0], "value", None), ast.Constant) else node.body
    out: list[str] = []
    for stmt in body:
        for c in ast.walk(stmt):
            if isinstance(c, ast.Constant) and not isinstance(c.value, bool) and (
                    (isinstance(c.value, str) and 0 < len(c.value) <= 40) or isinstance(c.value, (int, float))):
                r = repr(c.value)
                if r not in out:
                    out.append(r)
    return out[:limit]


def _signature(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    a = fn.args
    parts = [p.arg for p in a.posonlyargs] + [p.arg for p in a.args]
    n_def = len(a.defaults)
    out = []
    for i, name in enumerate(parts):
        out.append(f"{name}=" if i >= len(parts) - n_def else name)
    if a.vararg:
        out.append(f"*{a.vararg.arg}")
    for kw, default in zip(a.kwonlyargs, a.kw_defaults):
        out.append(f"{kw.arg}=" if default is not None else f"*{kw.arg}")
    if a.kwarg:
        out.append(f"**{a.kwarg.arg}")
    return f"({', '.join(out)})"
