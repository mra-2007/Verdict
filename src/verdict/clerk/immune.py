"""Immune memory: every bug Verdict proves becomes a check it re-runs on every future change.

Written by code, only from PROVEN findings:
  - contracts that state the behaviour the code should have (a PR's promise, a fix, a reproduction), e.g.
    {"call": "average([])", "expect": "no_error"}
  - reproduction tests whose bisect/revert proved them (they pass on good code and fail on the bug)
Pinned *changes* (same_as_base) are never stored: a change may be intended, a proven bug is not.

Keyed by the repository's first commit, so every clone and every fork of the same project shares it.
"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Any

from . import _connect

MAX_RECALL = 10


def _table(conn) -> None:
    conn.execute("""
        CREATE TABLE IF NOT EXISTS immune (
            id INTEGER PRIMARY KEY,
            repo_key TEXT NOT NULL,
            kind TEXT NOT NULL,              -- contract | test
            body TEXT NOT NULL,              -- json: {call, expect} or {name, content}
            body_sha TEXT NOT NULL,
            title TEXT,
            source_case TEXT,
            evidence_id TEXT,
            created REAL,
            UNIQUE(repo_key, kind, body_sha)
        )""")


def remember(repo_key: str, kind: str, body: dict[str, Any], title: str, source_case: str,
             evidence_id: str) -> bool:
    if not repo_key or kind not in ("contract", "test"):
        return False
    text = json.dumps(body, sort_keys=True)
    sha = hashlib.sha256(text.encode()).hexdigest()
    conn = _connect()
    try:
        _table(conn)
        cur = conn.execute("INSERT OR IGNORE INTO immune (repo_key, kind, body, body_sha, title, source_case, "
                           "evidence_id, created) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                           (repo_key, kind, text, sha, (title or "")[:200], source_case[:100], evidence_id,
                            time.time()))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def recall(repo_key: str, limit: int = MAX_RECALL) -> list[dict[str, Any]]:
    if not repo_key:
        return []
    conn = _connect()
    try:
        _table(conn)
        rows = conn.execute("SELECT * FROM immune WHERE repo_key = ? ORDER BY id DESC LIMIT ?",
                            (repo_key, limit)).fetchall()
    finally:
        conn.close()
    out = []
    for r in rows:
        item = dict(r)
        item["body"] = json.loads(item["body"])
        out.append(item)
    return out
