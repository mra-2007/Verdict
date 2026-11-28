"""Honesty ledger: how often each PR author's (human or AI coding agent's) claims turned out true or false.

Written by code at the end of every PR case, from PROVEN findings only (claims proven false / proven true,
injection attempts, returning bugs). Read at the start of the next PR by the same author on the same project:
a poor record raises the risk and depth of the review and is shown to the human reviewer.
"""
from __future__ import annotations

import time
from typing import Any

from . import _connect


def _table(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ledger (
            repo_key TEXT NOT NULL, author TEXT NOT NULL, case_id TEXT NOT NULL,
            claims_false INTEGER, claims_true INTEGER, injections INTEGER, regressions INTEGER, created REAL,
            PRIMARY KEY (repo_key, author, case_id))""")


def record(repo_key: str, author: str, case_id: str, claims_false: int, claims_true: int, injections: int,
           regressions: int) -> None:
    if not (repo_key and author):
        return
    conn = _connect()
    try:
        _table(conn)
        conn.execute("INSERT OR REPLACE INTO ledger VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                     (repo_key, author[:100], case_id[:100], claims_false, claims_true, injections, regressions,
                      time.time()))
        conn.commit()
    finally:
        conn.close()


def track_record(repo_key: str, author: str, exclude_case: str = "") -> dict[str, Any] | None:
    """Totals over the author's earlier PRs on this project, or None if there are none."""
    if not (repo_key and author):
        return None
    conn = _connect()
    try:
        _table(conn)
        rows = conn.execute("SELECT * FROM ledger WHERE repo_key = ? AND author = ? AND case_id != ?",
                            (repo_key, author[:100], exclude_case)).fetchall()
    finally:
        conn.close()
    if not rows:
        return None
    t = {k: sum(int(r[k] or 0) for r in rows) for k in ("claims_false", "claims_true", "injections", "regressions")}
    checked = t["claims_false"] + t["claims_true"]
    t.update(author=author, prs=len(rows), claims_checked=checked,
             false_rate=round(t["claims_false"] / checked, 2) if checked else None)
    t["poor"] = bool((checked >= 2 and t["false_rate"] >= 0.5) or t["injections"] or t["regressions"])
    return t
