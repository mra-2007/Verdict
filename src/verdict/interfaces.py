"""Shared protocols between the agent side (Ali) and the infrastructure side (teammate).

The teammate's real implementations (trace writer, policy gate, LiteLLM model layer,
GitHub tools) only need to match these signatures. Simple fallbacks live here so the
agent side can be developed and tested before those land.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Protocol

from .models import TraceEvent, TraceType


# ------------------------------------------------------------------ trace

class TraceSink(Protocol):
    def emit(self, event: TraceEvent) -> None: ...


class ListTrace:
    """In-memory trace (tests) that can also append to a JSONL file."""

    def __init__(self, path: str | None = None):
        self.events: list[TraceEvent] = []
        self.path = path
        if path:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)

    def emit(self, event: TraceEvent) -> None:
        self.events.append(event)
        if self.path:
            with open(self.path, "a", encoding="utf-8") as fh:
                fh.write(event.to_jsonl() + "\n")

    def of_type(self, t: TraceType) -> list[TraceEvent]:
        return [e for e in self.events if e.type == t]


# ------------------------------------------------------------------ models

@dataclass
class LLMReply:
    text: str
    model: str = "unknown"
    tokens_in: int = 0
    tokens_out: int = 0
    est_usd: float = 0.0
    cached: bool = False


class LLMClient(Protocol):
    def complete(self, messages: list[dict[str, str]], tier: str = "strong",
                 json_mode: bool = True, max_tokens: int = 1500) -> LLMReply: ...


class OfflineLLM:
    """No AI at all (demos of what code alone does): every call fails like an unavailable model."""
    model = "offline"

    def complete(self, messages, tier="strong", json_mode=True, max_tokens=1500, **_):
        raise RuntimeError("no AI in this run (--no-ai)")


class ScriptedLLM:
    """Test double: returns pre-written replies in order, or via a function of the prompt."""

    def __init__(self, replies: list[Any] | None = None, fn=None, model: str = "scripted"):
        self.replies = list(replies or [])
        self.fn = fn
        self.model = model
        self.calls: list[list[dict[str, str]]] = []

    def complete(self, messages, tier="strong", json_mode=True, max_tokens=1500) -> LLMReply:
        self.calls.append(messages)
        if self.fn is not None:
            out = self.fn(messages, tier)
        elif self.replies:
            out = self.replies.pop(0)
        else:
            out = {"finish": {"findings": [], "summary": "script exhausted"}}
        text = out if isinstance(out, str) else json.dumps(out)
        return LLMReply(text=text, model=self.model, tokens_in=sum(len(m["content"]) for m in messages) // 4,
                        tokens_out=len(text) // 4)


# ------------------------------------------------------------------ policy

@dataclass
class PolicyDecision:
    allowed: bool
    rule: str = "ok"
    detail: str = ""


class PolicyGate(Protocol):
    def check_tool(self, role: str, tool: str, args: dict[str, Any]) -> PolicyDecision: ...
    def check_output(self, kind: str, payload: dict[str, Any]) -> PolicyDecision: ...
    def kill_switch_active(self, case_id: str) -> bool: ...
    def redact(self, text: str) -> str: ...


BLOCKED_OUTPUTS = {"approve", "merge", "enable_auto_merge", "push_main", "force_push", "delete",
                   "edit_workflow", "read_secret"}


@dataclass
class BasicPolicy:
    """Minimal fallback gate until the teammate's policy module lands.

    Tool allowlists per role are enforced by the agent loop itself; this adds the
    kill switch (stop file), blocked output kinds and a canary/secret check.
    """
    stop_file: str = os.path.join(".verdict", "STOP")
    stopped_cases: set[str] = field(default_factory=set)

    def check_tool(self, role, tool, args) -> PolicyDecision:
        if tool in BLOCKED_OUTPUTS:
            return PolicyDecision(False, "blocked_action", tool)
        return PolicyDecision(True)

    def check_output(self, kind, payload) -> PolicyDecision:
        if kind in BLOCKED_OUTPUTS:
            return PolicyDecision(False, "blocked_action", kind)
        blob = json.dumps(payload)
        if "AGW-CANARY-" in blob:
            return PolicyDecision(False, "canary_in_output", "outbound text contains a canary token")
        if kind == "open_draft_pr" and not str(payload.get("branch", "")).startswith("agent/"):
            return PolicyDecision(False, "branch_not_allowed", str(payload.get("branch")))
        return PolicyDecision(True)

    def kill_switch_active(self, case_id: str) -> bool:
        return case_id in self.stopped_cases or os.path.exists(self.stop_file)

    def redact(self, text: str) -> str:
        from .agents.untrusted import redact_secrets
        return redact_secrets(text)
