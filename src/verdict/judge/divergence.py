"""Divergence trace: the first step where the old and the new code part ways, found by running both.

A proven behaviour change says THAT a call gives a different result (total([1.006]): 1.01 before, 1.0 now).
This shows WHERE: the call runs line by line in the sandbox on both versions (sys.settrace, the repository's
own files only), recording each executed line and the values of the local variables. The two runs are aligned
by STATE (event kind, variable values, return value or exception), not by line numbers or variable names, so
a renamed parameter or moved code is not a difference; the first step where the state differs is reported,
with the source line each version was executing. Code only, no AI; replayable like every other experiment.
"""
from __future__ import annotations

import difflib
import json
from typing import Any

MARK = "@@VERDICT-TRACE@@"
MAX_EVENTS = 600

SCRIPT = r'''
import ast, importlib, json, linecache, os, re, sys
sys.path.insert(0, ".")
SPEC = json.loads(SPEC_JSON)
ROOT = os.path.abspath(".")
HERE = os.path.abspath(__file__)
ADDR = re.compile(r" at 0x[0-9a-fA-F]+")
events = []

def short(v):
    if callable(v) or type(v).__name__ in ("module", "type"):
        return "<" + type(v).__name__ + ">"
    try:
        r = repr(v)
    except Exception:
        r = "<" + type(v).__name__ + ">"
    r = ADDR.sub("", r)
    return r if len(r) <= 80 else r[:77] + "..."

def tracer(frame, event, arg):
    fn = os.path.abspath(frame.f_code.co_filename)
    if not fn.startswith(ROOT + os.sep) or fn == HERE or os.sep + "." in fn[len(ROOT):]:
        return None
    if event in ("line", "return", "exception") and len(events) < MAX_EVENTS:
        loc = {k: short(v) for k, v in list(frame.f_locals.items())[:10] if not k.startswith("__")}
        ev = {"e": event, "f": os.path.relpath(fn, ROOT).replace(os.sep, "/"), "l": frame.f_lineno,
              "fn": frame.f_code.co_name, "src": linecache.getline(fn, frame.f_lineno).strip()[:140], "loc": loc}
        if event == "return":
            ev["ret"] = short(arg)
        if event == "exception":
            ev["exc"] = arg[0].__name__
        events.append(ev)
    return tracer

try:
    f = getattr(importlib.import_module(SPEC["module"]), SPEC["func"])
    args = [ast.literal_eval(a) for a in SPEC["args"]]
    kwargs = {k: ast.literal_eval(v) for k, v in SPEC["kwargs"].items()}
except Exception as e:
    print(MARK + json.dumps({"result": {"status": "import_error", "value": type(e).__name__}, "events": []}))
    raise SystemExit(0)
sys.settrace(tracer)
try:
    out = {"status": "ok", "value": short(f(*args, **kwargs))}
except BaseException as e:
    out = {"status": "raised", "value": type(e).__name__}
finally:
    sys.settrace(None)
print(MARK + json.dumps({"result": out, "events": events, "truncated": len(events) >= MAX_EVENTS}))
'''


def script_for(module: str, func: str, args_src: list[str], kwargs_src: dict[str, str]) -> str:
    spec = json.dumps({"module": module, "func": func, "args": args_src, "kwargs": kwargs_src})
    return SCRIPT.replace("SPEC_JSON", repr(spec)).replace("MARK", repr(MARK)).replace("MAX_EVENTS", str(MAX_EVENTS))


def read(output: str) -> dict[str, Any] | None:
    for line in reversed((output or "").splitlines()):
        if line.startswith(MARK):
            try:
                return json.loads(line[len(MARK):])
            except json.JSONDecodeError:
                return None
    return None


def _canon(text: Any) -> str:
    """Values compared the way contracts compare them: 30 and 30.0 (or [1] and [1.0]) are the same value."""
    import ast

    def num(v):
        if isinstance(v, bool) or v is None:
            return v
        if isinstance(v, (int, float)):
            return float(v)
        if isinstance(v, (list, tuple)):
            return type(v)(num(x) for x in v)
        if isinstance(v, dict):
            return {k: num(x) for k, x in v.items()}
        return v
    if text is None:
        return ""
    try:
        return repr(num(ast.literal_eval(str(text))))
    except Exception:
        return str(text)


def _state(e: dict[str, Any]) -> tuple:
    """What the program state is at this step, independent of names and line numbers."""
    return (e.get("e"), tuple(sorted(_canon(v) for v in (e.get("loc") or {}).values())),
            _canon(e.get("ret")) if "ret" in e else None, e.get("exc"))


def _view(e: dict[str, Any], i: int) -> dict[str, Any]:
    out = {"step": i + 1, "where": f"{e.get('f')}:{e.get('l')}", "fn": e.get("fn"), "src": e.get("src", ""),
           "event": e.get("e"), "values": dict(list((e.get("loc") or {}).items())[:5])}
    if "ret" in e:
        out["returned"] = e["ret"]
    if "exc" in e:
        out["raised"] = e["exc"]
    return out


def first_divergence(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The first step where the two runs' states differ, with the step before it as context. None: same run."""
    a, b = [_state(e) for e in old], [_state(e) for e in new]
    for tag, i1, _i2, j1, _j2 in difflib.SequenceMatcher(a=a, b=b, autojunk=False).get_opcodes():
        if tag == "equal":
            continue
        return {"same_steps": min(i1, j1),
                "old_before": _view(old[i1 - 1], i1 - 1) if i1 > 0 else None,
                "new_before": _view(new[j1 - 1], j1 - 1) if j1 > 0 else None,
                "old_step": _view(old[i1], i1) if i1 < len(old) else None,
                "new_step": _view(new[j1], j1) if j1 < len(new) else None}
    return None


def where(result: dict[str, Any]) -> str:
    """A short, stable signature of the divergence point (compared by replay)."""
    d = result.get("divergence") or {}
    o, n = d.get("old_step") or {}, d.get("new_step") or {}
    return f"{o.get('where')}|{o.get('event')}|{n.get('where')}|{n.get('event')}" if d else ""
