import os
import re
import sqlite3
from pathlib import Path
from verdict.agents.untrusted import clean


def _connect():
    path = Path(os.environ.get(
        "VERDICT_MEMORY_DB",
        ".verdict/memory.sqlite3"
    ))
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    path.chmod(0o600)
    conn.row_factory = sqlite3.Row

    conn.execute("""
        CREATE TABLE IF NOT EXISTS precedents (
            id INTEGER PRIMARY KEY,
            repo TEXT NOT NULL,
            signature TEXT NOT NULL,
            classification TEXT NOT NULL,
            summary TEXT NOT NULL,
            passed INTEGER NOT NULL,
            failed INTEGER NOT NULL,
            evidence_ref TEXT NOT NULL,
            UNIQUE(repo, signature, evidence_ref)
        )
    """)
    return conn


def record_precedent(
    repo, signature, classification,
    summary, passed, failed, evidence_ref
):
    if not repo or not signature:
        raise ValueError("Repository and signature required")

    if passed < 0 or failed < 0 or passed + failed == 0:
        raise ValueError("Invalid run counts")

    conn = _connect()

    try:
        with conn:
            conn.execute("""
                INSERT INTO precedents
                (repo, signature, classification, summary,
                 passed, failed, evidence_ref)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(repo, signature, evidence_ref)
                DO UPDATE SET
                    classification=excluded.classification,
                    summary=excluded.summary,
                    passed=excluded.passed,
                    failed=excluded.failed
            """, (
                clean(repo, 500),
                clean(signature, 500),
                clean(classification, 100),
                clean(summary, 2000),
                passed,
                failed,
                clean(evidence_ref, 500)
            ))
    finally:
        conn.close()


def _words(text):
    return set(re.findall(
        r"[a-z0-9]+", text.lower()
    )) - {"test", "tests", "py"}


def recall_precedent(repo, signature):
    query = _words(signature)

    if not query:
        return []

    conn = _connect()

    try:
        rows = conn.execute("""
            SELECT * FROM precedents
            WHERE repo = ?
            ORDER BY id DESC
        """, (clean(repo, 500),)).fetchall()
    finally:
        conn.close()

    matches = []
    rows = [dict(r) for r in rows]
    if not rows:
        return []

    # k-nearest neighbours on TF-IDF vectors (cosine similarity): finds the closest past proven failures even
    # when they are worded differently (test_average_empty ~ "average of an empty cart")
    from ..ml.knn import TfidfKNN
    index = TfidfKNN([r['signature'] for r in rows])
    neighbours = index.query(signature, k=3)

    for i, score in neighbours:
        item = rows[i]
        item["similarity"] = round(score, 3)
        item["method"] = "knn (tf-idf, cosine)"
        item["failure_rate"] = round(
            item["failed"] /
            (item["passed"] + item["failed"]), 3
        )
        item["historical_only"] = True
        matches.append(item)

    matches.sort(
        key=lambda x: (x["similarity"], x["id"]),
        reverse=True
    )

    return matches[:3]
