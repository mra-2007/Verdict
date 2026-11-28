"""Property fuzzing for contracts: the AI writes the SHAPE of the inputs, code tries hundreds of them.

    {"call": "total(lists(floats(0, 100, decimals=3), max_size=4))", "expect": "same_as_base"}

Code generates the inputs (seeded, so replays get the same ones), runs every call on base and head, and shrinks
the first difference to the smallest example it can find (e.g. `total([1.006])`). A weak model does not need to
guess the magic value; it only needs to say "a list of prices".

Generators (arguments must be literals or other generators):
  ints(lo, hi)  floats(lo, hi, decimals=None)  lists(gen, min_size=0, max_size=5)  strings(max_size=8)
  bools()  one_of(a, b, ...)  none_or(gen)
"""
from __future__ import annotations

import ast
import hashlib
import random
import string
from typing import Any

GENERATORS = {"ints", "floats", "lists", "strings", "bools", "one_of", "none_or"}
DEFAULT_RUNS = 200
MAX_RUNS = 300
MAX_FUZZ_PER_CALL = 3


class FuzzError(ValueError):
    pass


# ---------------------------------------------------------------------- parsing (AST -> spec)
def has_generator(node: ast.AST) -> bool:
    return any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in GENERATORS
               for n in ast.walk(node))


def _lit(node: ast.AST, src: str) -> Any:
    text = ast.get_source_segment(src, node) or ""
    try:
        return ast.literal_eval(text)
    except Exception:
        raise FuzzError(f"not a literal or generator: {text[:50]}") from None


def spec_of(node: ast.AST, src: str) -> tuple:
    """A generator spec for one argument: ("lit", v) | ("ints", lo, hi) | ... ."""
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in GENERATORS:
        name = node.func.id
        kw = {k.arg: k.value for k in node.keywords}
        pos = list(node.args)

        def num(i: int, key: str, default: Any) -> Any:
            n = pos[i] if i < len(pos) else kw.get(key)
            return default if n is None else _lit(n, src)

        if name == "ints":
            lo, hi = int(num(0, "lo", -1000)), int(num(1, "hi", 1000))
            if lo > hi:
                raise FuzzError("ints(lo, hi) needs lo <= hi")
            return ("ints", lo, hi)
        if name == "floats":
            lo, hi = float(num(0, "lo", -1000.0)), float(num(1, "hi", 1000.0))
            dec = num(2, "decimals", None)
            if lo > hi:
                raise FuzzError("floats(lo, hi) needs lo <= hi")
            return ("floats", lo, hi, None if dec is None else max(0, min(6, int(dec))))
        if name == "lists":
            if not pos:
                raise FuzzError("lists(gen, ...) needs an element generator")
            lo, hi = int(num(1, "min_size", 0)), int(num(2, "max_size", 5))
            return ("lists", spec_of(pos[0], src), max(0, lo), max(lo, min(hi, 20)))
        if name == "strings":
            return ("strings", max(0, min(int(num(0, "max_size", 8)), 40)))
        if name == "bools":
            return ("bools",)
        if name == "one_of":
            if not pos:
                raise FuzzError("one_of(...) needs choices")
            return ("one_of", [spec_of(p, src) for p in pos[:10]])
        if name == "none_or":
            if not pos:
                raise FuzzError("none_or(gen) needs a generator")
            return ("none_or", spec_of(pos[0], src))
    if isinstance(node, (ast.List, ast.Tuple)) and has_generator(node):
        return ("seq", "list" if isinstance(node, ast.List) else "tuple", [spec_of(e, src) for e in node.elts])
    if isinstance(node, ast.Dict) and has_generator(node):
        return ("dict", [(_lit(k, src), spec_of(v, src)) for k, v in zip(node.keys, node.values)])
    if isinstance(node, ast.Call):
        raise FuzzError(f"unknown generator; use one of {sorted(GENERATORS)}")
    return ("lit", _lit(node, src))


# ---------------------------------------------------------------------- generation
def seed_for(call: str, expect: str) -> int:
    return int(hashlib.sha256(f"{call}|{expect}".encode()).hexdigest()[:12], 16)


def _float(rng: random.Random, lo: float, hi: float, dec: int | None) -> float:
    r = rng.random()
    if r < 0.15:
        v = rng.choice([lo, hi, 0.0 if lo <= 0 <= hi else lo])
    elif r < 0.45:   # money-like values whose 3rd decimal is 5 or 6: rounding and float traps
        v = round(rng.uniform(lo, hi), 2) + rng.choice([0.005, 0.006, 0.004, 0.0049999])
        v = min(max(v, lo), hi)
    else:
        v = rng.uniform(lo, hi)
    return round(v, dec) if dec is not None else round(v, 6)


def generate(spec: tuple, rng: random.Random) -> Any:
    kind = spec[0]
    if kind == "lit":
        return spec[1]
    if kind == "ints":
        lo, hi = spec[1], spec[2]
        if rng.random() < 0.3:
            return rng.choice([x for x in (lo, hi, 0, 1, -1) if lo <= x <= hi] or [lo])
        return rng.randint(lo, hi)
    if kind == "floats":
        return _float(rng, spec[1], spec[2], spec[3])
    if kind == "lists":
        lo, hi = spec[2], spec[3]
        n = rng.choice([lo, min(lo + 1, hi)]) if rng.random() < 0.25 else rng.randint(lo, hi)
        return [generate(spec[1], rng) for _ in range(n)]
    if kind == "strings":
        alphabet = string.ascii_letters + string.digits + " -_.,"
        n = 0 if rng.random() < 0.15 else rng.randint(0, spec[1])
        return "".join(rng.choice(alphabet) for _ in range(n))
    if kind == "bools":
        return rng.random() < 0.5
    if kind == "one_of":
        return generate(rng.choice(spec[1]), rng)
    if kind == "none_or":
        return None if rng.random() < 0.25 else generate(spec[1], rng)
    if kind == "seq":
        vals = [generate(s, rng) for s in spec[2]]
        return vals if spec[1] == "list" else tuple(vals)
    if kind == "dict":
        return {k: generate(s, rng) for k, s in spec[1]}
    raise FuzzError(f"unknown spec {kind}")


def samples(arg_specs: list[tuple], kw_specs: dict[str, tuple], seed: int, runs: int) -> list[tuple[list, dict]]:
    rng = random.Random(seed)
    out, seen = [], set()
    for _ in range(runs * 3):
        a = [generate(s, rng) for s in arg_specs]
        k = {n: generate(s, rng) for n, s in kw_specs.items()}
        key = repr((a, sorted(k.items())))
        if key in seen:
            continue
        seen.add(key)
        out.append((a, k))
        if len(out) >= runs:
            break
    return out


# ---------------------------------------------------------------------- shrinking
def _smaller(v: Any) -> list[Any]:
    if isinstance(v, bool) or v is None:
        return []
    if isinstance(v, int):
        return [x for x in dict.fromkeys([0, 1, v // 2, abs(v)]) if x != v]
    if isinstance(v, float):
        c = [0.0, round(v % 1 + 1, 3), round(v % 10, 3),       # keep the fraction, drop the magnitude
             float(round(v)), round(v, 1), round(v, 2), round(v, 3), round(v / 2, 3)]
        return [x for x in dict.fromkeys(c) if x != v]
    if isinstance(v, str):
        return [x for x in dict.fromkeys(["", v[: len(v) // 2], v[1:], v[:-1]]) if x != v]
    if isinstance(v, (list, tuple)):
        typ = type(v)
        out: list[Any] = [typ()] if v else []
        for i in range(min(len(v), 8)):                          # drop one element
            out.append(typ(list(v[:i]) + list(v[i + 1:])))
        for i in range(min(len(v), 8)):                          # simplify one element
            for s in _smaller(v[i])[:6]:
                out.append(typ(list(v[:i]) + [s] + list(v[i + 1:])))
        return out
    if isinstance(v, dict):
        out = []
        for k in list(v)[:6]:
            for s in _smaller(v[k])[:3]:
                out.append({**v, k: s})
        return out
    return []


def shrink_candidates(args: list, kwargs: dict, limit: int = 60) -> list[tuple[list, dict]]:
    cands: list[tuple[list, dict]] = []
    for i, a in enumerate(args):
        for s in _smaller(a):
            cands.append((args[:i] + [s] + args[i + 1:], kwargs))
    for k, v in kwargs.items():
        for s in _smaller(v):
            cands.append((args, {**kwargs, k: s}))
    uniq = {repr(c): c for c in cands}
    return sorted(uniq.values(), key=lambda c: len(repr(c)))[:limit]


def render(callee: str, args: list, kwargs: dict) -> str:
    parts = [repr(a) for a in args] + [f"{k}={v!r}" for k, v in kwargs.items()]
    return f"{callee}({', '.join(parts)})"
