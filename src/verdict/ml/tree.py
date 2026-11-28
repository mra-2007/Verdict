"""CART decision tree (gini impurity, binary features) that explains its prediction as a rule path."""
from __future__ import annotations

import re
from collections import Counter
from typing import Any

# Each feature is a yes/no question about the CI log. Order is the order shown in explanations.
CI_PATTERNS: dict[str, str] = {
    "assertion_mismatch": r"assert|expected[: ]|received[: ]|AssertionError|toEqual|toBe\(",
    "timeout": r"time(d)? ?out|deadline exceeded|took longer than",
    "network_error": r"connection (refused|reset)|ECONNRESET|ECONNREFUSED|getaddrinfo|temporary failure in name|"
                     r"\b50[23]\b|network is unreachable|TLS handshake",
    "dependency_error": r"ModuleNotFoundError|ImportError|Cannot find module|No matching distribution|"
                        r"ResolutionImpossible|peer dep|ERESOLVE|version conflict|could not resolve dependenc",
    "infra_error": r"No space left|OOM|out of memory|exit code 137|runner (lost|shutdown)|cancelled by|"
                   r"The operation was canceled|disk full|lost communication",
    "flaky_words": r"flaky|intermittent|retry(ing)?|random seed|order[- ]dependent|race condition",
    "exception_trace": r"Traceback \(most recent call last\)|ZeroDivisionError|TypeError|KeyError|IndexError|"
                       r"AttributeError|ValueError|NullPointer|undefined is not",
    "date_mismatch": r"\b\d{4}-\d{2}-\d{2}\b.*\n?.*\b\d{4}-\d{2}-\d{2}\b",
    "tz_not_utc": r"\bTZ=(?!UTC\b|Etc/UTC\b|GMT\b)[A-Za-z_]+/",
    "passed_on_retry": r"passed on retry|succeeded after \d+ (re)?tr|rerun.*pass",
}


def ci_features(log: str, parsed: dict[str, Any] | None = None) -> dict[str, int]:
    text = log or ""
    f = {name: int(bool(re.search(p, text, re.I))) for name, p in CI_PATTERNS.items()}
    sig = (parsed or {}).get("timezone_signature") or {}
    if sig.get("consistent_with_timezone"):
        f["date_mismatch"] = f["tz_not_utc"] = 1
    failing = (parsed or {}).get("failing")
    f["many_failures"] = int(bool(failing) and len(failing) >= 5)
    return f


class DecisionTree:
    def __init__(self, max_depth: int = 5, min_leaf: int = 1):
        self.max_depth, self.min_leaf = max_depth, min_leaf
        self.root: dict[str, Any] = {}

    @staticmethod
    def _gini(labels: list[str]) -> float:
        n = len(labels)
        return 1.0 - sum((c / n) ** 2 for c in Counter(labels).values()) if n else 0.0

    def fit(self, X: list[dict[str, int]], y: list[str]) -> "DecisionTree":
        self.features = sorted({k for x in X for k in x})
        self.root = self._grow(list(range(len(X))), X, y, 0)
        return self

    def _grow(self, idx: list[int], X, y, depth: int) -> dict[str, Any]:
        labels = [y[i] for i in idx]
        counts = Counter(labels)
        node = {"counts": dict(counts), "label": counts.most_common(1)[0][0]}
        if depth >= self.max_depth or len(counts) == 1 or len(idx) <= self.min_leaf:
            return node
        best, best_gain = None, 0.0
        parent = self._gini(labels)
        for f in self.features:
            yes = [i for i in idx if X[i].get(f)]
            no = [i for i in idx if not X[i].get(f)]
            if len(yes) < self.min_leaf or len(no) < self.min_leaf:
                continue
            child = (len(yes) * self._gini([y[i] for i in yes]) + len(no) * self._gini([y[i] for i in no])) / len(idx)
            if parent - child > best_gain + 1e-12:
                best, best_gain = (f, yes, no), parent - child
        if best is None:
            return node
        f, yes, no = best
        node.update(feature=f, yes=self._grow(yes, X, y, depth + 1), no=self._grow(no, X, y, depth + 1))
        return node

    def predict_explain(self, x: dict[str, int]) -> tuple[str, float, list[str], int]:
        node, path = self.root, []
        while "feature" in node:
            hit = bool(x.get(node["feature"]))
            path.append(f"{node['feature']} = {'yes' if hit else 'no'}")
            node = node["yes"] if hit else node["no"]
        total = sum(node["counts"].values())
        return node["label"], node["counts"][node["label"]] / total, path, total

    def rules(self, node: dict[str, Any] | None = None, prefix: str = "") -> list[str]:
        """The whole tree as readable rules (for AGENT.md / judges)."""
        node = node or self.root
        if "feature" not in node:
            return [f"{prefix or 'always'} -> {node['label']} {node['counts']}"]
        out = []
        for branch, val in (("yes", "yes"), ("no", "no")):
            cond = f"{node['feature']}={val}"
            out += self.rules(node[branch], f"{prefix} AND {cond}" if prefix else cond)
        return out
