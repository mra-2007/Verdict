"""How Verdict's code navigator handles a big repository (code only, no AI, no network).

Usage:
    git clone --depth 1 https://github.com/django/django
    python bench/navigator_scale.py django "where are database migrations applied" "csrf token check middleware"

Prints the index build time, symbol count and the top 3 hits per question with their search time.
"""
from __future__ import annotations

import sys
import time

from verdict.judge import navigator


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print(__doc__)
        return 2
    repo, questions = argv[1], argv[2:] or ["where is the main entry point"]
    start = time.time()
    index = navigator.build(repo)
    built = time.time() - start
    files = len({s.file for s in index.symbols})
    print(f"{repo}: {len(index.symbols)} symbols in {files} files, indexed in {built:.1f} s")
    for q in questions:
        start = time.time()
        result = index.search(q, k=3)
        ms = (time.time() - start) * 1000
        hits = result.get("results") or result.get("hits") or []
        print(f"\n{q!r} ({ms:.0f} ms)")
        for h in hits[:3]:
            print(f"  {h.get('symbol') or h.get('name')}  ({h.get('file')})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
