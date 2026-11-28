"""Logistic regression (batch gradient descent, L2) with per-feature contributions for explanations."""
from __future__ import annotations

import math


class LogisticRegression:
    def __init__(self, names: list[str], lr: float = 0.5, epochs: int = 2000, l2: float = 0.01):
        self.names, self.lr, self.epochs, self.l2 = names, lr, epochs, l2
        self.w = [0.0] * len(names)
        self.b = 0.0

    @staticmethod
    def _sig(z: float) -> float:
        return 1.0 / (1.0 + math.exp(-max(-30.0, min(30.0, z))))

    def fit(self, X: list[list[float]], y: list[int]) -> "LogisticRegression":
        n, d = len(X), len(self.names)
        for _ in range(self.epochs):
            gw, gb = [0.0] * d, 0.0
            for xi, yi in zip(X, y):
                err = self._sig(sum(w * v for w, v in zip(self.w, xi)) + self.b) - yi
                for j in range(d):
                    gw[j] += err * xi[j]
                gb += err
            self.w = [w - self.lr * (g / n + self.l2 * w) for w, g in zip(self.w, gw)]
            self.b -= self.lr * gb / n
        return self

    def predict_explain(self, x: list[float]) -> tuple[float, list[str]]:
        contrib = [(w * v, name) for w, v, name in zip(self.w, x, self.names)]
        p = self._sig(sum(c for c, _ in contrib) + self.b)
        factors = [f"{name} (+{c:.2f})" for c, name in sorted(contrib, reverse=True) if c > 0.05]
        return p, factors
