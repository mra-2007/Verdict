"""JavaScript / TypeScript adapter (Node).

Tests run with Node's built-in runner (`node --test`, JUnit report) when the project uses it, otherwise with the
project's own `npm test` (pass/fail from the exit code). TypeScript runs through Node's type stripping
(`--experimental-strip-types`, Node 22.6+). Contracts call exported functions with JSON-literal arguments on base
and head, exactly like the Python contracts (see contracts.JS_SCRIPT).
"""
from __future__ import annotations

import json
import os
import re
import shutil
import xml.etree.ElementTree as ET

from .base import Mutant, TestRun

JS_EXT = (".js", ".mjs", ".cjs", ".jsx", ".ts", ".mts", ".cts", ".tsx")
TS_EXT = (".ts", ".mts", ".cts", ".tsx")
SKIP_DIRS = {"node_modules", ".git", "dist", "build", "coverage", ".next", ".verdict_shadow", ".verdict_solver"}
_TEST_RE = re.compile(r"(^|/)(test|tests|__tests__)/|\.(test|spec)\.(m|c)?[jt]sx?$")


def node_flags(files: list[str]) -> list[str]:
    """Type stripping only when TypeScript is involved (the flag needs Node 22.6+)."""
    return ["--experimental-strip-types", "--no-warnings"] if any(str(f).endswith(TS_EXT) for f in files) else []


def source_files(repo_path: str, tests: bool = False) -> list[str]:
    out = []
    for root, dirs, files in os.walk(repo_path):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS and not d.startswith(".")]
        for f in files:
            if f.endswith(JS_EXT) and not f.endswith(".d.ts"):
                rel = os.path.relpath(os.path.join(root, f), repo_path).replace(os.sep, "/")
                if bool(_TEST_RE.search(rel)) == tests:
                    out.append(rel)
    return sorted(out)


_EXPORTS = [
    re.compile(r"^\s*export\s+(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(([^)]*)\)", re.M),
    re.compile(r"^\s*export\s+(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*(?::[^=]+)?=\s*(?:async\s+)?(?:function\s*\(([^)]*)\)|\(([^)]*)\)\s*(?::[^=]+)?=>|([A-Za-z_$][\w$]*)\s*=>)", re.M),
    re.compile(r"^\s*(?:module\.)?exports\.([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:function\s*[\w$]*\s*\(([^)]*)\)|\(([^)]*)\)\s*=>)", re.M),
]
_MODULE_EXPORTS = re.compile(r"module\.exports\s*=\s*\{([^}]*)\}", re.S)
_EXPORT_LIST = re.compile(r"^\s*export\s*\{([^}]*)\}", re.M)
_FUNC_DEF = re.compile(r"^\s*(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)\s*\(([^)]*)\)|"
                       r"^\s*(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s+)?(?:function\s*\(([^)]*)\)|\(([^)]*)\)\s*=>)",
                       re.M)


def exported_functions(text: str) -> dict[str, str]:
    """{name: params} of functions a JS/TS module exports (ESM or CommonJS)."""
    out: dict[str, str] = {}
    for pat in _EXPORTS:
        for m in pat.finditer(text):
            params = next((g for g in m.groups()[1:] if g is not None), "")
            out[m.group(1)] = " ".join(params.split())
    local = {}
    for m in _FUNC_DEF.finditer(text):
        name = m.group(1) or m.group(3)
        params = next((g for g in (m.group(2), m.group(4), m.group(5)) if g is not None), "")
        local[name] = " ".join(params.split())
    for block in [m.group(1) for m in _MODULE_EXPORTS.finditer(text)] + [m.group(1) for m in _EXPORT_LIST.finditer(text)]:
        for item in block.split(","):
            item = item.strip()
            if not item:
                continue
            src, _, alias = item.partition(" as ")
            key, _, val = src.partition(":")
            name = (alias or key).strip()
            target = (val or key).strip()
            if re.fullmatch(r"[A-Za-z_$][\w$]*", name) and target in local:
                out.setdefault(name, local[target])
    return out


def required_args(params: str) -> int:
    """Parameters without a default value or rest marker: 'prices, code = null' -> 1."""
    depth, parts, cur = 0, [], ""
    for ch in str(params):
        if ch in "([{<":
            depth += 1
        elif ch in ")]}>":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return sum(1 for p in parts if p.strip() and "=" not in p and not p.strip().startswith("...")
               and not p.split(":", 1)[0].strip().endswith("?"))


def top_functions(repo_path: str) -> dict[str, tuple[str, int]]:
    """{'<file>::<name>': (source text of the function region, number of required args)} for exported functions."""
    out: dict[str, tuple[str, int]] = {}
    for rel in source_files(repo_path):
        try:
            text = open(os.path.join(repo_path, rel), encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        names = exported_functions(text)
        lines = text.splitlines()
        starts = []
        for n, line in enumerate(lines):
            m = _FUNC_DEF.match(line) or re.match(r"^\s*export\s+(?:default\s+)?(?:async\s+)?function\s*\*?\s*([A-Za-z_$][\w$]*)", line) \
                or re.match(r"^\s*export\s+(?:const|let|var)\s+([A-Za-z_$][\w$]*)", line) \
                or re.match(r"^\s*(?:module\.)?exports\.([A-Za-z_$][\w$]*)\s*=", line)
            if m:
                name = next(g for g in m.groups() if g)
                starts.append((n, name))
        for i, (n, name) in enumerate(starts):
            if name not in names:
                continue
            end = starts[i + 1][0] if i + 1 < len(starts) else len(lines)
            out[f"{rel}::{name}"] = ("\n".join(lines[n:end]).strip(), required_args(names[name]))
    return out


class JsAdapter:
    name: str = "javascript"
    probe_dir: str = "test"
    node: str = "node"
    docker_image: str = "node:22-slim"

    def detect(self, repo_path: str) -> bool:
        return os.path.exists(os.path.join(repo_path, "package.json"))

    def _pkg(self, repo_path: str) -> dict:
        try:
            with open(os.path.join(repo_path, "package.json"), encoding="utf-8") as fh:
                return json.load(fh)
        except (OSError, ValueError):
            return {}

    def install_cmd(self, repo_path: str) -> list[str] | None:
        pkg = self._pkg(repo_path)
        if not (pkg.get("dependencies") or pkg.get("devDependencies")):
            return None
        # --ignore-scripts: no install/postinstall scripts from untrusted code run during install
        lock = os.path.exists(os.path.join(repo_path, "package-lock.json"))
        return ["npm", "ci" if lock else "install", "--ignore-scripts", "--no-audit", "--no-fund"]

    def sandbox_install_cmd(self, repo_path: str) -> list[str]:
        return self.install_cmd(repo_path) or ["node", "--version"]

    def sandbox_env(self) -> dict[str, str]:
        return {"NODE_ENV": "test"}

    def uses_node_test(self, repo_path: str) -> bool:
        script = str((self._pkg(repo_path).get("scripts") or {}).get("test", ""))
        return not script or script.strip().startswith("node ") and "--test" in script

    def test_cmd(self, selector, report_path: str, repo_path: str | None = None) -> list[str]:
        files = list(selector) if isinstance(selector, (list, tuple)) else ([selector] if selector else [])
        files = [f.split("::", 1)[0] for f in files]
        if repo_path and not files and not self.uses_node_test(repo_path):
            return ["npm", "test", "--silent"]
        if not files and repo_path:
            files = source_files(repo_path, tests=True)
        return [self.node, *node_flags(files), "--test", "--test-reporter=junit",
                f"--test-reporter-destination={report_path}", "--test-reporter=spec",
                "--test-reporter-destination=stdout", *files]

    def parse(self, exit_code: int, output: str, report_path: str) -> TestRun:
        tests: dict[str, str] = {}
        messages: dict[str, str] = {}
        if os.path.exists(report_path):
            try:
                root = ET.parse(report_path).getroot()
                for case in root.iter("testcase"):
                    f = (case.get("file") or case.get("classname") or "").replace(os.sep, "/")
                    for marker in ("/test/", "/tests/", "/__tests__/", "/src/"):
                        if marker in f:
                            f = f[f.rindex(marker) + 1:]
                            break
                    tid = f"{os.path.basename(f) if '/' not in f else f}::{case.get('name', '')}"
                    outcome = "pass"
                    for child in case:
                        if child.tag in ("failure", "error"):
                            outcome = "fail"
                            messages[tid] = (child.get("message") or child.text or "").strip()[:400]
                        elif child.tag == "skipped":
                            outcome = "skip"
                    tests[tid] = outcome
            except ET.ParseError:
                pass
        passed = sum(1 for v in tests.values() if v == "pass")
        failed = sum(1 for v in tests.values() if v == "fail")
        ran = passed + failed
        if tests:
            status = "pass" if exit_code == 0 and failed == 0 else "fail" if failed else "error"
        else:                                  # npm test without a report: exit code only
            status = "pass" if exit_code == 0 else "fail" if exit_code == 1 else "error"
            ran = 1 if exit_code in (0, 1) else 0
            passed, failed = (1, 0) if exit_code == 0 else (0, 1 if exit_code == 1 else 0)
        return TestRun(status=status, exit_code=exit_code, ran=ran, passed=passed, failed=failed, errors=0,
                       tests=tests, failure_messages=messages, output=output)

    def is_test_file(self, path: str) -> bool:
        return str(path).endswith(JS_EXT) and bool(_TEST_RE.search(str(path).replace(os.sep, "/")))

    def probe_filename(self, probe_id: str) -> str:
        return f"test/verdict_probe_{probe_id}.test.mjs"

    _OPS = [(r">=", ">"), (r"<=", "<"), (r"(?<![=!<>])>(?![=>])", ">="), (r"(?<![=!<>])<(?![=<])", "<="),
            (r"===", "!=="), (r"!==", "==="), (r"&&", "||"), (r"\|\|", "&&"),
            (r"(?<![+\w])\+(?![+=])", "-"), (r"\btrue\b", "false"), (r"\bfalse\b", "true")]

    def mutants(self, source: str, file: str, lines: list[int], limit: int = 10) -> list[Mutant]:
        out: list[Mutant] = []
        src_lines = source.splitlines()
        for ln in lines:
            if not 1 <= ln <= len(src_lines):
                continue
            text = src_lines[ln - 1]
            code = text.split("//", 1)[0]
            if not code.strip() or code.strip().startswith(("import ", "export {", "*", "/*")):
                continue
            for pat, rep in self._OPS:
                for m in re.finditer(pat, code):
                    out.append(Mutant(file, ln, m.start(), m.end(), m.group(0), rep))
                    break
            for m in re.finditer(r"(?<![\w.])(\d+)(?![\w.])", code):
                out.append(Mutant(file, ln, m.start(), m.end(), m.group(1), str(int(m.group(1)) + 1)))
                break
            if len(out) >= limit:
                break
        return out[:limit]

    def public_api(self, repo_path: str) -> dict[str, str]:
        api: dict[str, str] = {}
        for rel in source_files(repo_path):
            try:
                text = open(os.path.join(repo_path, rel), encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for name, params in exported_functions(text).items():
                api[f"{rel}:{name}"] = f"({params})"
        return api

    @staticmethod
    def available() -> bool:
        return shutil.which("node") is not None


try:
    from . import register
    register("javascript", JsAdapter)
    register("typescript", JsAdapter)
except Exception:  # pragma: no cover
    pass
