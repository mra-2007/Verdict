"""Shadow replay: real inputs from the repository's own tests, replayed on the new code (code only, no AI).

1. Code runs the existing test suite on the BASE commit with a tiny pytest plugin that records every call into
   the functions the PR changed (only arguments that are plain literals, at most 30 per function).
2. Each recorded call becomes a contract `func(<same arguments>)` with expect `same_as_base`, run on base and head.
   A different result on head is a proven behaviour change, found with inputs the project itself uses.
3. Code also learns simple rules from what base returned for those inputs (never raises, never negative, at most
   2 decimals, same type every time) and says which rule a changed result breaks.
"""
from __future__ import annotations

import ast
import json
import os
from typing import Any

FOLDER = ".verdict_shadow"
PLUGIN = "verdict_shadow_plugin"
MAX_PER_FUNC = 30
MAX_FUNCS = 5
MAX_CALLS = 60
MAX_VARIANTS = 60      # amplified inputs, after the recorded ones

PLUGIN_SOURCE = r'''
"""Verdict shadow recorder (pytest plugin): records literal arguments of calls into the listed functions."""
import ast, json, os, sys, threading

_TARGETS = set(json.loads(os.environ.get("VERDICT_SHADOW_TARGETS", "[]")))
_NAMES = {t.rsplit(".", 1)[1] for t in _TARGETS}
_OUT = os.path.join(os.getcwd(), ".verdict_shadow", "calls.json")
_MAX = int(os.environ.get("VERDICT_SHADOW_MAX", "30"))
_calls = {}
_seen = set()


def _lit(v):
    try:
        r = repr(v)
        if len(r) > 300:
            return None
        back = ast.literal_eval(r)
        return r if back == v and type(back) is type(v) else None
    except Exception:
        return None


def _prof(frame, event, arg):
    if event != "call":
        return
    code = frame.f_code
    if code.co_name not in _NAMES:
        return
    key = "%s.%s" % (frame.f_globals.get("__name__", ""), code.co_name)
    if key not in _TARGETS or len(_calls.get(key, [])) >= _MAX:
        return
    n = code.co_argcount + code.co_kwonlyargcount
    names = code.co_varnames[:n]
    fn = frame.f_globals.get(code.co_name)
    defaults = {}
    if getattr(fn, "__code__", None) is code:     # an argument left at its default needs no literal
        pos_names = names[:code.co_argcount]
        for name, d in zip(pos_names[len(pos_names) - len(fn.__defaults__ or ()):], fn.__defaults__ or ()):
            defaults[name] = d
        defaults.update(fn.__kwdefaults__ or {})
    pos, kw, skipped = [], {}, False
    for i, name in enumerate(names):
        v = frame.f_locals.get(name)
        r = _lit(v)
        if r is None:
            if name in defaults and v is defaults[name]:
                skipped = True
                continue
            return
        if i < code.co_argcount and not skipped:
            pos.append(r)
        else:
            kw[name] = r
    sig = (key, tuple(pos), tuple(sorted(kw.items())))
    if sig in _seen:
        return
    _seen.add(sig)
    _calls.setdefault(key, []).append({"args": pos, "kwargs": kw})


def pytest_configure(config):
    sys.setprofile(_prof)
    threading.setprofile(_prof)


def pytest_unconfigure(config):
    sys.setprofile(None)
    threading.setprofile(None)
    os.makedirs(os.path.dirname(_OUT), exist_ok=True)
    with open(_OUT, "w", encoding="utf-8") as fh:
        json.dump(_calls, fh)
'''


def _render(func: str, args: list[str], kwargs: dict[str, str]) -> str | None:
    call = f"{func}({', '.join(list(args) + [f'{k}={v}' for k, v in kwargs.items()])})"
    try:
        ast.parse(call, mode="eval")
        return call
    except SyntaxError:
        return None


def _mutants(src: str) -> list[str]:
    """Nearby values of one literal argument (test amplification: inputs the tests did not try)."""
    try:
        v = ast.literal_eval(src)
    except Exception:
        return []
    out: list[Any] = []
    if isinstance(v, bool):
        out = [not v]
    elif isinstance(v, int):
        out = [v + 1, v - 1] + ([0] if v else [])
    elif isinstance(v, float):
        out = [v + 1.0, -v if v else 1.5]
    elif isinstance(v, str):
        out = [x for x in (v.upper(), v + "-X_9", "") if x != v]
    elif isinstance(v, (list, tuple)):
        out = [type(v)()] + ([v[:1] * 2, v[::-1]] if v else [])
    return [repr(x) for x in out if repr(x) != src][:3]


def calls_from(recorded: dict[str, list[dict[str, Any]]]) -> list[tuple[str, str]]:
    """[(target, 'func(args...)')] from the recorder's JSON (literals only, deduped, capped)."""
    out: list[tuple[str, str]] = []
    for target, items in list(recorded.items())[:MAX_FUNCS]:
        func = target.rsplit(".", 1)[1]
        for it in items[:MAX_PER_FUNC]:
            call = _render(func, list(it.get("args", [])), dict(it.get("kwargs") or {}))
            if call:
                out.append((target, call))
    return out[:MAX_CALLS]


def amplified(recorded: dict[str, list[dict[str, Any]]], seen: set[str]) -> list[tuple[str, str]]:
    """Test amplification: each recorded call with ONE argument moved to a nearby value (a number +-1, a string
    upper-cased or with symbols added, an empty list...), i.e. inputs the project's own tests did not try."""
    out: list[tuple[str, str]] = []
    seen = set(seen)
    for target, items in list(recorded.items())[:MAX_FUNCS]:
        func = target.rsplit(".", 1)[1]
        for it in items[:MAX_PER_FUNC]:
            args, kwargs = list(it.get("args", [])), dict(it.get("kwargs") or {})
            options = [(args[:i] + [m] + args[i + 1:], kwargs) for i, a in enumerate(args) for m in _mutants(a)]
            options += [(args, {**kwargs, k: m}) for k, a in kwargs.items() for m in _mutants(a)]
            for a2, k2 in options:
                call = _render(func, a2, k2)
                if call and call not in seen:
                    seen.add(call)
                    out.append((target, call))
    return out[:MAX_VARIANTS]


def _value(text: str):
    if not str(text).startswith("returned "):
        return None, False
    try:
        return ast.literal_eval(str(text)[len("returned "):]), True
    except Exception:
        return None, False


def _decimals(v: float) -> int:
    t = repr(v)
    return len(t.split(".", 1)[1]) if "." in t and "e" not in t else 0


def learn_rules(rows: list[dict[str, Any]]) -> list[str]:
    """Rules base followed on every recorded input (needs at least 3 inputs)."""
    base = [r for r in rows if r.get("ran")]
    if len(base) < 3:
        return []
    vals = [_value(r.get("base", "")) for r in base]
    rules = []
    if all(ok for _, ok in vals):
        rules.append("never raises")
        nums = [v for v, _ in vals if isinstance(v, (int, float)) and not isinstance(v, bool)]
        if len(nums) == len(vals):
            if all(v >= 0 for v in nums):
                rules.append("never returns a negative number")
            floats = [v for v in nums if isinstance(v, float)]
            if floats and all(_decimals(v) <= 2 for v in floats):
                rules.append("returns at most 2 decimals")
        kinds = {type(v).__name__ for v, _ in vals}
        if len(kinds) == 1:
            rules.append(f"always returns {kinds.pop()}")
    return rules


def broken_rule(rule: str, head_text: str) -> bool:
    v, ok = _value(head_text)
    if rule == "never raises":
        return not ok
    if not ok:
        return False
    if rule == "never returns a negative number":
        return isinstance(v, (int, float)) and not isinstance(v, bool) and v < 0
    if rule == "returns at most 2 decimals":
        return isinstance(v, float) and _decimals(v) > 2
    if rule.startswith("always returns "):
        return type(v).__name__ != rule[len("always returns "):]
    return False


def read(wt: str) -> dict[str, list[dict[str, Any]]]:
    path = os.path.join(wt, FOLDER, "calls.json")
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}
