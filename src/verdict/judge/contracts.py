"""Contracts: one-line executable checks written by the AI, run by code on base and head.

A contract is {"call": "average([])", "expect": "no_error"}. The AI decides WHAT to check (a claim of the
PR, an edge case it suspects); code parses it (literals only, no arbitrary code), runs the call on both
versions in the sandbox and decides whether it holds. Supported expectations:

  no_error        the call returns normally
  raises:Name     the call raises that exception type
  equals:<lit>    the call returns a value equal to the literal
  same_as_base    head behaves exactly like base (same value or same exception)  [default]
"""
from __future__ import annotations

import ast
import itertools
import json
import re
from dataclasses import dataclass, field
from typing import Any

MARK = "@@VERDICT-CONTRACTS@@"
MAX_CONTRACTS = 12
EXPECTS = ("no_error", "raises:", "equals:", "same_as_base")


class ContractError(ValueError):
    pass


@dataclass
class Contract:
    call: str
    expect: str
    module: str = ""
    func: str = ""
    args_src: list[str] = field(default_factory=list)
    kwargs_src: dict[str, str] = field(default_factory=dict)
    expect_src: str | None = None
    callee: str = ""                                  # text before "(", e.g. "calc.total"
    fuzz_args: list | None = None                     # generator specs when the AI asked for fuzzing
    fuzz_kwargs: dict = field(default_factory=dict)
    runs: int = 0

    @property
    def fuzz(self) -> bool:
        return self.fuzz_args is not None


def _literal_src(node: ast.AST, src: str) -> str:
    text = ast.get_source_segment(src, node) or ""
    try:
        ast.literal_eval(text)
    except Exception:
        raise ContractError(f"argument is not a plain literal: {text[:60]}") from None
    return text


def parse(raw: Any) -> Contract:
    """Validate one contract. Only `name(literals)` / `pkg.mod.name(literals)` calls are accepted."""
    if not isinstance(raw, dict):
        raise ContractError("contract must be an object with 'call' and 'expect'")
    call = str(raw.get("call", "")).strip()
    expect = str(raw.get("expect", "same_as_base") or "same_as_base").strip()
    if not expect.startswith(EXPECTS):
        raise ContractError(f"unknown expect '{expect[:40]}' (use no_error, raises:Name, equals:<value>, same_as_base)")
    try:
        node = ast.parse(call, mode="eval").body
    except SyntaxError:
        raise ContractError(f"not a valid call: {call[:80]}") from None
    if not isinstance(node, ast.Call):
        raise ContractError(f"not a function call: {call[:80]}")
    parts, f = [], node.func
    while isinstance(f, ast.Attribute):
        parts.insert(0, f.attr)
        f = f.value
    if not isinstance(f, ast.Name):
        raise ContractError("call a function by name, e.g. total([1.0]) or calc.total([1.0])")
    parts.insert(0, f.id)
    c = Contract(call=call, expect=expect, module=".".join(parts[:-1]), func=parts[-1],
                 callee=".".join(parts))
    from . import fuzz as F
    if any(F.has_generator(a) for a in node.args) or any(F.has_generator(k.value) for k in node.keywords):
        if expect.startswith("equals:"):
            raise ContractError("fuzzed contracts use same_as_base, no_error or raises:Name (not equals:)")
        try:
            c.fuzz_args = [F.spec_of(a, call) for a in node.args]
            for kw in node.keywords:
                if kw.arg is None:
                    raise ContractError("**kwargs are not supported in contracts")
                c.fuzz_kwargs[kw.arg] = F.spec_of(kw.value, call)
        except F.FuzzError as exc:
            raise ContractError(str(exc)) from None
        c.runs = max(10, min(int(raw.get("runs") or F.DEFAULT_RUNS), F.MAX_RUNS))
        return c
    c.args_src = [_literal_src(a, call) for a in node.args]
    for kw in node.keywords:
        if kw.arg is None:
            raise ContractError("**kwargs are not supported in contracts")
        c.kwargs_src[kw.arg] = _literal_src(kw.value, call)
    if expect.startswith("equals:"):
        c.expect_src = expect.split(":", 1)[1].strip()
        try:
            ast.literal_eval(c.expect_src)
        except Exception:
            raise ContractError(f"equals: needs a literal value, got {c.expect_src[:40]}") from None
    if expect.startswith("raises:") and not expect.split(":", 1)[1].strip().isidentifier():
        raise ContractError("raises: needs an exception name, e.g. raises:ValueError")
    return c


SCRIPT = r'''
import ast, importlib, json, sys
sys.path.insert(0, ".")
spec = json.loads(SPEC_JSON)
out = []
for c in spec:
    try:
        f = getattr(importlib.import_module(c["module"]), c["func"])
    except Exception as e:
        out.append({"status": "import_error", "value": type(e).__name__ + ": " + str(e)[:120]})
        continue
    try:
        args = [ast.literal_eval(a) for a in c["args"]]
        kwargs = {k: ast.literal_eval(v) for k, v in c["kwargs"].items()}
        r = f(*args, **kwargs)
        if hasattr(r, "__next__") and hasattr(r, "__iter__") and not isinstance(r, (str, bytes, dict)):
            import itertools      # an iterator (enumerate, map, generator): compare what it yields, not its address
            r = list(itertools.islice(r, 50))
        item = {"status": "ok", "value": repr(r)[:200]}
        if c.get("expect_src") is not None:
            item["eq"] = bool(r == ast.literal_eval(c["expect_src"]))
        out.append(item)
    except Exception as e:
        out.append({"status": "raised", "value": type(e).__name__, "message": str(e)[:120]})
print(MARK + json.dumps(out))
'''


JS_SCRIPT = r'''
import { pathToFileURL } from "node:url";
import path from "node:path";
const SPEC = JSON.parse(SPEC_JSON);
const MARK = "@@VERDICT-CONTRACTS@@";
function show(v) {
  if (v === undefined) return "undefined";
  if (typeof v === "number") return Number.isNaN(v) ? "NaN" : String(v);
  if (typeof v === "bigint") return v.toString() + "n";
  if (typeof v === "function") return "[Function " + (v.name || "anonymous") + "]";
  try { const s = JSON.stringify(v); return s === undefined ? String(v) : s; } catch (e) { return String(v); }
}
const out = [];
for (const c of SPEC) {
  let f;
  try {
    const mod = await import(pathToFileURL(path.resolve(c.file)).href);
    f = mod[c.func] ?? (mod.default && mod.default[c.func]) ??
        (typeof mod.default === "function" && mod.default.name === c.func ? mod.default : undefined);
    if (typeof f !== "function") throw new Error("not an exported function: " + c.func);
  } catch (e) { out.push({status: "import_error", value: String((e && e.message) || e).slice(0, 120)}); continue; }
  try {
    let r = f(...c.args);
    if (r && typeof r.then === "function") r = await r;
    const item = {status: "ok", value: show(r).slice(0, 200)};
    if (c.has_expect) item.eq = JSON.stringify(r) === JSON.stringify(c.expect);
    out.push(item);
  } catch (e) {
    out.push({status: "raised", value: (e && e.constructor && e.constructor.name) || "Error",
              message: String((e && e.message) || e).slice(0, 120)});
  }
}
console.log(MARK + JSON.stringify(out));
'''


def js_script_for(contracts: list[Contract]) -> str:
    """Node script for JavaScript/TypeScript contracts: c.module is the module's file path in the repository."""
    spec = []
    for c in contracts:
        exp = ast.literal_eval(c.expect_src) if c.expect_src is not None else None
        spec.append({"file": c.module, "func": c.func, "args": [ast.literal_eval(a) for a in c.args_src],
                     "expect": exp, "has_expect": c.expect_src is not None})
    return f"const SPEC_JSON = {json.dumps(json.dumps(spec))};\n" + JS_SCRIPT


_JS_WORDS = {"null": "None", "undefined": "None", "true": "True", "false": "False"}
_PY_WORDS = {"None": "null", "True": "true", "False": "false"}


def _outside_strings(text: str, fn) -> str:
    out, buf, i, quote = [], [], 0, None
    while i < len(text):
        ch = text[i]
        if quote:
            out.append(ch)
            if ch == "\\" and i + 1 < len(text):
                out.append(text[i + 1])
                i += 2
                continue
            if ch == quote:
                quote = None
        elif ch in "'\"`":
            out.append(fn("".join(buf)))
            buf = []
            out.append("'" if ch == "`" else ch)
            quote = ch
        else:
            buf.append(ch)
        i += 1
    out.append(fn("".join(buf)))
    return "".join(out).replace("`", "'")


def js_to_py(text: str) -> str:
    """JS literal syntax -> Python literal syntax (null/undefined/true/false, unquoted object keys)."""
    def conv(seg: str) -> str:
        seg = re.sub(r"\b(null|undefined|true|false)\b", lambda m: _JS_WORDS[m.group(1)], seg)
        return re.sub(r"([{,]\s*)([A-Za-z_$][\w$]*)\s*:", lambda m: f"{m.group(1)}'{m.group(2)}':", seg)
    return _outside_strings(str(text), conv)


def py_to_js(text: str) -> str:
    """Show a call the way a JavaScript developer writes it (display only)."""
    return _outside_strings(str(text), lambda seg: re.sub(r"\b(None|True|False)\b", lambda m: _PY_WORDS[m.group(1)], seg))


def script_for(contracts: list[Contract]) -> str:
    spec = [{"module": c.module, "func": c.func, "args": c.args_src, "kwargs": c.kwargs_src,
             "expect_src": c.expect_src} for c in contracts]
    return f"SPEC_JSON = {json.dumps(json.dumps(spec))}\nMARK = {MARK!r}\n" + SCRIPT


def read_output(output: str, n: int) -> list[dict[str, Any]] | None:
    for line in reversed((output or "").splitlines()):
        if line.startswith(MARK):
            try:
                res = json.loads(line[len(MARK):])
            except ValueError:
                return None
            return res if isinstance(res, list) and len(res) == n else None
    return None


def show(res: dict[str, Any]) -> str:
    if res.get("status") == "ok":
        return f"returned {res.get('value')}"
    if res.get("status") == "raised":
        return f"raised {res.get('value')}"
    return f"could not run ({res.get('value')})"


_ADDR = re.compile(r" at 0x[0-9a-fA-F]+")


def same(a: dict[str, Any], b: dict[str, Any]) -> bool:
    """Same outcome; 0 and 0.0 (or [1] and [1.0]) count as the same value. An object shown by its memory address
    (`<enumerate object at 0x7f...>`) is compared without the address: a new address is not new behaviour."""
    if a.get("status") != b.get("status"):
        return False
    if a.get("value") == b.get("value"):
        return True
    if _ADDR.sub("", str(a.get("value"))) == _ADDR.sub("", str(b.get("value"))):
        return True
    if a.get("status") == "ok":
        try:
            return ast.literal_eval(str(a.get("value"))) == ast.literal_eval(str(b.get("value")))
        except Exception:
            return False
    return False


def holds(c: Contract, res: dict[str, Any], base: dict[str, Any] | None) -> bool:
    st = res.get("status")
    if c.expect == "no_error":
        return st == "ok"
    if c.expect.startswith("raises:"):
        return st == "raised" and res.get("value") == c.expect.split(":", 1)[1].strip()
    if c.expect.startswith("equals:"):
        return st == "ok" and bool(res.get("eq"))
    return base is not None and same(res, base)


def instance(c: Contract, args: list, kwargs: dict) -> Contract:
    """One concrete call of a fuzzed contract."""
    from .fuzz import render
    return Contract(call=render(c.callee, args, kwargs), expect=c.expect, module=c.module, func=c.func,
                    args_src=[repr(a) for a in args], kwargs_src={k: repr(v) for k, v in kwargs.items()},
                    callee=c.callee)


def fails(c: Contract, b: dict[str, Any], h: dict[str, Any]) -> bool:
    """For fuzzing: does this input show the problem the contract looks for?"""
    if b.get("status") == "import_error" or h.get("status") == "import_error":
        return False
    if c.expect == "same_as_base":
        return b.get("status") == "ok" and not same(b, h)
    return not holds(c, h, b)


def evaluate(contracts: list[Contract], base_res: list[dict], head_res: list[dict]) -> dict[str, Any]:
    return summarize(rows_for(contracts, base_res, head_res))


def rows_for(contracts: list[Contract], base_res: list[dict], head_res: list[dict]) -> list[dict[str, Any]]:
    rows = []
    for c, b, h in zip(contracts, base_res, head_res):
        ran = b.get("status") != "import_error" and h.get("status") != "import_error"
        row = {"call": c.call, "expect": c.expect, "base": show(b), "head": show(h), "ran": ran,
               "module": c.module, "func": c.func,
               "head_error": h.get("value") if h.get("status") == "raised" else None,
               "base_error": b.get("value") if b.get("status") == "raised" else None}
        if ran:
            row["holds_base"] = holds(c, b, b)
            row["holds_head"] = holds(c, h, b)
            row["changed"] = not same(b, h)
        elif b.get("status") == "import_error" and h.get("status") != "import_error" and c.expect != "same_as_base":
            # a function new in this PR: nothing to compare with, but a stated result on the new code can be
            # checked. "ran" stays False, so every base-vs-head fact ignores this row; only head claims use it.
            row["head_only"] = True
            row["holds_head"] = holds(c, h, None)
            row["base"] = "did not exist (new in this PR)"
        rows.append(row)
    return rows


def real_change(x: dict[str, Any]) -> bool:
    """A same_as_base row where base and head behave differently. Base rejecting the input with a domain error
    (ValueError, ZeroDivisionError...) and head accepting it counts: behaviour changed. A base TypeError does not
    (the call does not fit the old signature; the API check reports renames)."""
    if x.get("expect") != "same_as_base" or not x.get("changed") or not x.get("ran", True):
        return False
    be = x.get("base_error")
    return be is None or (be != "TypeError" and x.get("head_error") != be)


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    ok = [r for r in rows if r["ran"]]
    return {
        "contracts": rows,
        "broken_on_head": [r["call"] for r in ok if not r["holds_head"] and r["expect"] != "same_as_base"],
        "fixed_by_pr": [r["call"] for r in ok if r["expect"] != "same_as_base" and r["holds_head"]
                        and not r["holds_base"]],
        "changed": [r["call"] for r in ok if real_change(r)],
        "ran": len(ok),
        "head_only": len([r for r in rows if r.get("head_only")]),
    }


# ---------------------------------------------------------------- fallback inputs (code, no AI)
_POOL1 = ["[]", "[0]", "[1]", "[1.005]", "[1.006]", "[2.675]", "[0.125, 0.375]", "[49.99]", "[50]", "[60]",
          "[-1]", "0", "1", "-1", "0.5", "1.005", "2.675", "50", "None", "''", "'a'", "'Hello World, a long title'"]
_POOLN = ["[]", "[1.006]", "[50]", "[60]", "0", "1", "1.005", "None", "''"]


def fallback_contracts(functions: list[tuple[str, str, int]], limit: int = MAX_CONTRACTS * 3,
                       seeds: dict[str, list[str]] | None = None) -> list[Contract]:
    """Generic edge-case calls for changed functions: used only when no agent ran any contract. `seeds` are the
    constants written inside each function (see adapters.python.function_constants); they are tried first."""
    out: list[Contract] = []
    for module, name, n in functions:
        if n > 3:
            continue
        mined = [x for x in (seeds or {}).get(f"{module}.{name}", []) if x not in _POOL1]
        one = mined + [x for x in _POOL1 if x not in mined]
        many = mined[:4] + [x for x in _POOLN if x not in mined]
        combos = [()] if n == 0 else ([(x,) for x in one] if n == 1 else
                                     list(itertools.islice(itertools.product(many, repeat=n), 30)))
        for args in combos:
            callee = f"{module}.{name}" if module and re.fullmatch(r"[A-Za-z_][\w.]*", module) else name
            call = f"{callee}({', '.join(args)})"
            out.append(parse({"call": call, "expect": "same_as_base"}))
            if len(out) >= limit:
                return out
    return out
