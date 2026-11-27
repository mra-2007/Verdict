"""Per-case budget shared by every agent in the case."""
from __future__ import annotations

import time

from ..interfaces import LLMReply
from ..models import Budget, Cost


class BudgetTracker:
    def __init__(self, budget: Budget):
        self.budget = budget
        self.start = time.monotonic()
        self.cost = Cost()

    def add(self, reply: LLMReply) -> None:
        self.cost.calls += 1
        self.cost.tokens_in += reply.tokens_in
        self.cost.tokens_out += reply.tokens_out
        self.cost.est_usd = round(self.cost.est_usd + reply.est_usd, 6)
        if reply.model not in self.cost.models:
            self.cost.models.append(reply.model)

    def exceeded(self) -> str | None:
        if self.cost.calls >= self.budget.max_calls:
            return "max_calls"
        if self.cost.tokens_in + self.cost.tokens_out >= self.budget.max_tokens:
            return "max_tokens"
        if time.monotonic() - self.start >= self.budget.max_seconds:
            return "max_seconds"
        return None

    def remaining_calls(self) -> int:
        return max(0, self.budget.max_calls - self.cost.calls)
