"""Hypothesis board: the agent's visible beliefs, each tied to evidence."""
from __future__ import annotations

from ..models import Hypothesis, HypothesisStatus


class HypothesisBoard:
    SUPPORT, REJECT = 0.9, 0.1

    def __init__(self):
        self.items: dict[str, Hypothesis] = {}

    def add(self, text: str, confidence: float = 0.5, opened_by: str = "lead") -> Hypothesis:
        hid = f"H{len(self.items) + 1}"
        h = Hypothesis(id=hid, text=text[:300], confidence=_clip(confidence), opened_by=opened_by)
        self._settle(h)
        self.items[hid] = h
        return h

    def update(self, hid: str, confidence: float, evidence_ids: list[str]) -> Hypothesis:
        h = self.items[hid]
        h.confidence = _clip(confidence)
        h.evidence_ids = sorted(set(h.evidence_ids) | set(evidence_ids))
        self._settle(h)
        return h

    def _settle(self, h: Hypothesis) -> None:
        if h.confidence >= self.SUPPORT:
            h.status = HypothesisStatus.SUPPORTED
        elif h.confidence <= self.REJECT:
            h.status = HypothesisStatus.REJECTED
        else:
            h.status = HypothesisStatus.OPEN

    def all_settled(self) -> bool:
        return bool(self.items) and all(h.status != HypothesisStatus.OPEN for h in self.items.values())

    def close_open(self) -> None:
        for h in self.items.values():
            if h.status == HypothesisStatus.OPEN:
                h.status = HypothesisStatus.UNRESOLVED

    def render(self) -> str:
        if not self.items:
            return "(no hypotheses yet - add some with update_hypotheses)"
        return "\n".join(f"{h.id} [{h.status.value} {h.confidence:.2f}] {h.text}"
                         f"{' evidence=' + ','.join(h.evidence_ids) if h.evidence_ids else ''}"
                         for h in self.items.values())

    def snapshot(self) -> list[Hypothesis]:
        return [h.model_copy() for h in self.items.values()]


def _clip(x) -> float:
    try:
        return max(0.0, min(1.0, float(x)))
    except (TypeError, ValueError):
        return 0.5
