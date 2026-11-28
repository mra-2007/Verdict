"""Solver proof: an SMT solver (CrossHair + Z3) searches ALL inputs for one where old and new code differ.

Random fuzzing tries a few hundred inputs; the solver reasons about the code's branches and looks for any input
that makes the base and head versions of a function behave differently (different return value or exception).
What it finds is only a candidate: Verdict then runs that exact input on base and head for real (a contract),
and only that run can prove anything.

Types: the solver needs parameter types. They come from the function's own annotations or from the AI
(`solver_check` tool). Type text is checked against a small whitelist before it is written into code.
"""
from __future__ import annotations

import ast
import os
import re
from typing import Any

SAFE_TYPE_NAMES = {"int", "float", "str", "bool", "bytes", "None", "list", "dict", "tuple", "set", "frozenset",
                   "Optional", "Union", "List", "Dict", "Tuple", "Set", "Any", "object"}
MAX_FUNCS = 3
PER_FUNC_TIMEOUT_S = 40
WRAPPER = ".verdict_solver"


def safe_type(text: str) -> bool:
    """Only simple builtin/typing types (they are written into a Python file)."""
    text = str(text or "").strip()
    if not text or len(text) > 80:
        return False
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return False
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id not in SAFE_TYPE_NAMES:
            return False
        if isinstance(node, ast.Constant) and node.value is not None and node.value is not Ellipsis:
            return False
        if not isinstance(node, (ast.Expression, ast.Name, ast.Subscript, ast.Tuple, ast.BinOp, ast.BitOr,
                                 ast.Load, ast.Constant, ast.Index if hasattr(ast, "Index") else ast.Load)):
            return False
    return True


def signature(source: str, func: str) -> list[dict[str, Any]] | None:
    """[{name, annotation}] for the positional parameters of module-level `func`, or None."""
    try:
        tree = ast.parse(source)
    except SyntaxError:
        return None
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == func:
            if isinstance(node, ast.AsyncFunctionDef) or node.args.vararg or node.args.kwarg:
                return None
            params = list(node.args.posonlyargs) + list(node.args.args) + list(node.args.kwonlyargs)
            return [{"name": a.arg, "annotation": ast.unparse(a.annotation) if a.annotation else None,
                     "kwonly": a in node.args.kwonlyargs} for a in params]
    return None


def wrapper_source(base_mod: str, head_mod: str, func: str, params: list[dict[str, Any]],
                   types: dict[str, str]) -> str | None:
    """Two typed wrappers with the same signature calling the base and head versions (positional args)."""
    sig, call = [], []
    for p in params:
        t = types.get(p["name"]) or p.get("annotation")
        if not t or not safe_type(t):
            return None
        sig.append(f"{p['name']}: {t}")
        call.append(f"{p['name']}={p['name']}" if p.get("kwonly") else p["name"])
    s, c = ", ".join(sig), ", ".join(call)
    names = ", ".join(p["name"] for p in params)
    # NaN/inf inputs are skipped (same sentinel on both sides): a counterexample must be a plain literal that
    # Verdict can then run for real.
    return ("import math\nfrom typing import Any, Dict, List, Optional, Set, Tuple, Union\n"
            f"import {base_mod} as _b\nimport {head_mod} as _h\n\n\n"
            "def _ok(*vals):\n    for v in vals:\n"
            "        if isinstance(v, float) and not math.isfinite(v):\n            return False\n"
            "        if isinstance(v, (list, tuple, set, frozenset)) and not _ok(*v):\n            return False\n"
            "        if isinstance(v, dict) and not _ok(*v.keys(), *v.values()):\n            return False\n"
            "    return True\n\n\n"
            f"def base({s}) -> object:\n    if not _ok({names}):\n        return 'skipped'\n"
            f"    return _b.{func}({c})\n\n\n"
            f"def head({s}) -> object:\n    if not _ok({names}):\n        return 'skipped'\n"
            f"    return _h.{func}({c})\n")


_GIVEN = re.compile(r"Given:\s*\((.*)\),\s*$", re.S)


def parse(output: str) -> dict[str, Any] | None:
    """{'args': 'xs=[]', 'base': ..., 'head': ...} from `crosshair diffbehavior` output, or None (no difference)."""
    lines = [ln.rstrip() for ln in str(output).splitlines()]
    for i, ln in enumerate(lines):
        if ln.startswith("Given: ("):
            block = ln
            j = i + 1
            while not block.rstrip().endswith("),") and j < len(lines):
                block += " " + lines[j].strip()
                j += 1
            m = _GIVEN.match(block.strip())
            if not m:
                return None
            rest = [x.strip() for x in lines[j:j + 2]]
            base = next((x.split(":", 1)[1].strip() for x in rest if x.split(":", 1)[0].strip().endswith(".base")), "")
            head = next((x.split(":", 1)[1].strip() for x in rest if x.split(":", 1)[0].strip().endswith(".head")), "")
            return {"args": m.group(1).strip(), "base": base, "head": head}
    return None


def call_from(func: str, args: str, params: list[dict[str, Any]]) -> str | None:
    """'total([0.01495, -0.43005], "TEN")' from the solver's 'prices=[...], code='TEN'' text (literals only)."""
    try:
        call = ast.parse(f"_f({args})", mode="eval").body
    except SyntaxError:
        return None
    if not isinstance(call, ast.Call) or call.args:
        return None
    values = {}
    for kw in call.keywords:
        try:
            ast.literal_eval(kw.value)
        except Exception:
            return None
        values[kw.arg] = ast.unparse(kw.value)
    pos = [values[p["name"]] for p in params if not p.get("kwonly") and p["name"] in values]
    kws = [f"{p['name']}={values[p['name']]}" for p in params if p.get("kwonly") and p["name"] in values]
    if len(pos) + len(kws) != len(values):
        return None
    return f"{func}({', '.join(pos + kws)})"


def available(python: str) -> bool:
    import subprocess
    try:
        return subprocess.run([python, "-c", "import crosshair"], capture_output=True, timeout=30).returncode == 0
    except Exception:
        return False


def module_file(wt: str, module: str) -> str | None:
    for rel in (module.replace(".", "/") + ".py", module.replace(".", "/") + "/__init__.py"):
        if os.path.exists(os.path.join(wt, rel)):
            return rel
    return None
