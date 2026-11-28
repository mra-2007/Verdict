"""TF-IDF vectors + cosine similarity + k-nearest neighbours (pure Python)."""
from __future__ import annotations

import math
import re
from collections import Counter

_SPLIT = re.compile(r"[A-Za-z]+|\d+")


def tokens(text: str) -> list[str]:
    """Words, split snake_case / CamelCase / paths, plus word bigrams (keeps 'test_average_empty' close to
    'average empty')."""
    words = []
    for raw in re.findall(r"[A-Za-z0-9_]+", text or ""):
        for part in _SPLIT.findall(raw.replace("_", " ")):
            for w in re.findall(r"[A-Z]?[a-z]+|[A-Z]+(?![a-z])|\d+", part) or [part]:
                w = w.lower()
                if len(w) >= 2 and w not in {"py", "test", "tests", "the", "and", "of"}:
                    words.append(w)
    return words + [f"{a} {b}" for a, b in zip(words, words[1:])]


class TfidfKNN:
    def __init__(self, docs: list[str]):
        self.docs = [Counter(tokens(d)) for d in docs]
        n = len(self.docs)
        df = Counter(t for d in self.docs for t in d)
        self.idf = {t: math.log((1 + n) / (1 + c)) + 1.0 for t, c in df.items()}
        self.vecs = [self._vec(d) for d in self.docs]

    def _vec(self, counts: Counter) -> dict[str, float]:
        v = {t: (1 + math.log(c)) * self.idf.get(t, 1.0) for t, c in counts.items()}
        norm = math.sqrt(sum(x * x for x in v.values())) or 1.0
        return {t: x / norm for t, x in v.items()}

    def query(self, text: str, k: int = 3, min_score: float = 0.05) -> list[tuple[int, float]]:
        q = self._vec(Counter(tokens(text)))
        scores = [(i, sum(q.get(t, 0.0) * w for t, w in v.items())) for i, v in enumerate(self.vecs)]
        scores = [(i, s) for i, s in scores if s >= min_score]
        return sorted(scores, key=lambda x: -x[1])[:k]
