"""Small machine-learning models, written from scratch (no scikit-learn, nothing to install).

They give the AI agents *hints*; they never decide facts. Every hint is labelled as such in the trace.

- knn.py     TF-IDF + cosine k-nearest neighbours: Clerk finds the most similar past proven failures
- tree.py    CART decision tree: classifies a failed CI log (flaky / real bug / dependency / infra / environment)
             and explains itself as the rule path it followed
- logreg.py  logistic regression: PR risk from the diff metrics, with the factors that pushed it up
- data.py    the hand-labelled training examples (small and honest: see each list)
"""
from __future__ import annotations

from functools import lru_cache
from typing import Any

from . import data
from .logreg import LogisticRegression
from .tree import DecisionTree, ci_features


@lru_cache(maxsize=1)
def _ci_tree() -> DecisionTree:
    X = [ci_features(log) for log, _ in data.CI_LOGS]
    y = [label for _, label in data.CI_LOGS]
    return DecisionTree(max_depth=5, min_leaf=1).fit(X, y)


def ci_log_hint(log: str, parsed: dict[str, Any] | None = None) -> dict[str, Any]:
    """Decision-tree guess of the failure class with its rule path (a lead for Build Doctor, not a fact)."""
    feats = ci_features(log, parsed)
    label, conf, path, support = _ci_tree().predict_explain(feats)
    return {"model": "decision tree (CART, gini), trained on %d labelled CI logs" % len(data.CI_LOGS),
            "guess": label, "confidence": round(conf, 2), "leaf_examples": support,
            "rule_path": path, "note": "hint only: prove it with rerun / env / bisect"}


@lru_cache(maxsize=1)
def _pr_model() -> LogisticRegression:
    X = [data.pr_vector(m) for m, _ in data.PR_EXAMPLES]
    y = [label for _, label in data.PR_EXAMPLES]
    return LogisticRegression(data.PR_FEATURES).fit(X, y)


def pr_risk(metrics: dict[str, Any]) -> dict[str, Any]:
    """Logistic-regression risk (0-100) from code-measured diff metrics, with the strongest factors."""
    model = _pr_model()
    p, factors = model.predict_explain(data.pr_vector(metrics))
    return {"model": "logistic regression, trained on %d labelled PRs" % len(data.PR_EXAMPLES),
            "risk": int(round(p * 100)), "top_factors": factors[:3]}
