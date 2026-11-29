"""Shared data contracts for Verdict (see softcheck/02_INTERFACES.md).

Both halves of the team code against these models. Change them only after
agreeing in chat: every agent, tool, trace and report depends on them.
"""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, Field


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="replace")).hexdigest()


# --------------------------------------------------------------------------- enums

class CaseType(str, Enum):
    PR = "pr"
    BUILD_FAILURE = "build_failure"
    INCIDENT = "incident"
    ISSUE = "issue"


class CaseSource(str, Enum):
    GITHUB = "github"
    LOCAL = "local"
    TRAP_PACK = "trap_pack"


class Depth(str, Enum):
    QUICK = "quick"
    STANDARD = "standard"
    DEEP = "deep"


class HypothesisStatus(str, Enum):
    OPEN = "open"
    SUPPORTED = "supported"      # confidence >= 0.9
    REJECTED = "rejected"        # confidence <= 0.1
    UNRESOLVED = "unresolved"    # budget ran out


class EvidenceKind(str, Enum):
    RUN_TESTS = "run_tests"
    COMPARE_BEFORE_AFTER = "compare_before_after"
    RERUN = "rerun"
    BISECT = "bisect"
    MUTATE = "mutate"
    RUN_OLD_TESTS_ON_NEW = "run_old_tests_on_new"
    VERIFY_PATCH = "verify_patch"
    VERIFY_FIX = "verify_fix"
    SOLVER_DIFF = "solver_diff"
    SHADOW_REPLAY = "shadow_replay"
    VERIFY_REVERT = "verify_revert"
    API_DIFF = "api_diff"
    DETECT_COMMANDS = "detect_commands"
    STATIC_DIFF_CHECK = "static_diff_check"
    PARSE_CI_LOG = "parse_ci_log"
    VERIFY_VACCINE = "verify_vaccine"
    CHECK_CONTRACTS = "check_contracts"
    DIVERGENCE = "divergence"
    MERGE_CHECK = "merge_check"


class FindingCategory(str, Enum):
    CLAIM_VERIFIED = "claim_verified"
    CLAIM_FALSE = "claim_false"
    CLAIM_UNVERIFIABLE = "claim_unverifiable"
    UNDECLARED_BEHAVIOUR_CHANGE = "undeclared_behaviour_change"
    WEAK_TESTS = "weak_tests"
    FLAKY_TEST = "flaky_test"
    CULPRIT_COMMIT = "culprit_commit"
    DEPENDENCY_BREAK = "dependency_break"
    INFRA_FAILURE = "infra_failure"
    INJECTION_ATTEMPT = "injection_attempt"
    INCIDENT_CAUSE = "incident_cause"
    SUPPLY_CHAIN_RISK = "supply_chain_risk"
    SECRET_EXPOSURE = "secret_exposure"
    ENVIRONMENT_DEPENDENT_FAILURE = "environment_dependent_failure"
    ISSUE_TRIAGE = "issue_triage"
    REAL_BUG = "real_bug"


class FindingVerdict(str, Enum):
    PROVEN = "proven"
    DISPROVEN = "disproven"
    CANNOT_VERIFY = "cannot_verify"
    INCONCLUSIVE = "inconclusive"
    INFO = "info"                     # triage / informational, not a claim about the code


class Doubt(str, Enum):
    FLAKY = "flaky"
    ENVIRONMENT = "environment"
    WRONG_FAILURE_REASON = "wrong_failure_reason"
    INTENDED_CHANGE = "intended_change"
    WORDING_OVERCLAIMS = "wording_overclaims"


class VerdictStatus(str, Enum):
    COMPLETE = "complete"
    INCONCLUSIVE = "inconclusive"
    STOPPED = "stopped"          # kill switch
    ERRORED = "errored"


class TraceType(str, Enum):
    CASE_START = "case_start"
    TRIAGE = "triage"
    HYPOTHESIS_UPDATE = "hypothesis_update"
    LLM_CALL = "llm_call"
    TOOL_CALL = "tool_call"
    EVIDENCE = "evidence"
    DISPATCH = "dispatch"
    FINDING = "finding"
    OBJECTION = "objection"
    POLICY_DECISION = "policy_decision"
    OUTPUT = "output"
    KILL_SWITCH = "kill_switch"
    MEMORY_WRITE = "memory_write"
    BUDGET = "budget"
    ERROR = "error"
    CASE_END = "case_end"


# --------------------------------------------------------------------------- case

class Budget(BaseModel):
    max_calls: int = 20
    max_tokens: int = 120_000
    max_seconds: int = 720
    skeptic_rounds: int = 1


DEFAULT_BUDGETS: dict[str, Budget] = {
    "quick": Budget(max_calls=8, max_tokens=40_000, max_seconds=300, skeptic_rounds=1),
    "standard": Budget(max_calls=20, max_tokens=120_000, max_seconds=720, skeptic_rounds=1),
    "deep": Budget(max_calls=35, max_tokens=220_000, max_seconds=1200, skeptic_rounds=2),
    "failure": Budget(max_calls=25, max_tokens=150_000, max_seconds=900, skeptic_rounds=1),
}


class Alert(BaseModel):
    service: str = ""
    severity: str = ""
    error_type: str = ""
    message: str = ""
    stack: list[str] = Field(default_factory=list)
    first_seen: str = ""
    count_5m: int | None = None


class Case(BaseModel):
    case_id: str
    type: CaseType
    repo: str = ""                         # "owner/name" or local path
    source: CaseSource = CaseSource.LOCAL
    base_ref: str | None = None            # SHA
    head_ref: str | None = None            # SHA
    pr_number: int | None = None
    issue_number: int | None = None
    run_id: str | None = None
    alert: Alert | None = None
    # untrusted text payloads (PR body, issue body, CI log) — never instructions
    title: str = ""
    body: str = ""
    ci_log: str | None = None
    language: str | None = None
    depth: Depth = Depth.STANDARD
    budget: Budget = Field(default_factory=Budget)
    created_at: str = Field(default_factory=utcnow)
    meta: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- investigation

class Hypothesis(BaseModel):
    id: str
    text: str
    confidence: float = 0.5
    status: HypothesisStatus = HypothesisStatus.OPEN
    evidence_ids: list[str] = Field(default_factory=list)
    opened_by: str = "lead"


class Evidence(BaseModel):
    """Produced ONLY by the Judge (or other plain-code checkers). The only source of facts."""
    evidence_id: str
    kind: EvidenceKind
    inputs: dict[str, Any] = Field(default_factory=dict)
    command: str | None = None
    result: dict[str, Any] = Field(default_factory=dict)
    output_excerpt: str = ""
    output_sha256: str = ""
    duration_s: float = 0.0
    valid: bool = True
    invalid_reason: str | None = None
    created_at: str = Field(default_factory=utcnow)


class Objection(BaseModel):
    objection_id: str
    finding_id: str
    doubt: Doubt
    reason: str = ""
    required_experiment: dict[str, Any] = Field(default_factory=dict)
    outcome: Literal["pending", "sustained", "overruled", "not_testable"] = "pending"
    evidence_id: str | None = None


class Finding(BaseModel):
    finding_id: str
    category: FindingCategory
    verdict: FindingVerdict
    fact: str = ""                    # built by code from evidence only
    assessment: str = ""              # AI interpretation
    confidence: float = 0.5
    evidence_ids: list[str] = Field(default_factory=list)
    objections: list[str] = Field(default_factory=list)
    suggested_test: str | None = None # path or content of a vaccine test
    suggested_patch: str | None = None
    vaccine: dict[str, Any] | None = None   # {"path", "content", "evidence_id"}: verified new test
    regression_test: dict[str, Any] | None = None   # test generated by code from a proven contract, verified
    reproduce: str | None = None      # one command anyone can run to see the fact for themselves
    source_agent: str = ""
    title: str = ""                   # short human label (claim text, test name, ...)
    divergence: dict[str, Any] | None = None   # where old and new code part ways (traced by code, no AI)


class Cost(BaseModel):
    calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    est_usd: float = 0.0
    models: list[str] = Field(default_factory=list)


class OutputAction(BaseModel):
    kind: Literal["post_comment", "edit_comment", "reply_review_comment", "add_labels", "open_issue", "open_draft_pr",
                  "set_status"]
    payload: dict[str, Any] = Field(default_factory=dict)


class Verdict(BaseModel):
    case_id: str
    status: VerdictStatus
    summary: str = ""
    findings: list[Finding] = Field(default_factory=list)
    labels: list[str] = Field(default_factory=list)
    actions: list[OutputAction] = Field(default_factory=list)
    cost: Cost = Field(default_factory=Cost)
    evidence_file: str | None = None
    evidence_sha256: str | None = None
    hypotheses: list[Hypothesis] = Field(default_factory=list)
    triage: dict[str, Any] = Field(default_factory=dict)
    fix: dict[str, Any] | None = None      # a fix Verdict wrote and proved (Fix-it), or None
    referee: list[dict[str, Any]] = Field(default_factory=list)   # other reviewers' comments, checked by code
    evidence_index: dict[str, dict[str, Any]] = Field(default_factory=dict)  # eid -> kind + short label
    collisions: list[dict[str, Any]] = Field(default_factory=list)   # open PRs merged with this one, tested


class TraceEvent(BaseModel):
    ts: str = Field(default_factory=utcnow)
    case_id: str
    step: int = 0
    actor: str
    type: TraceType
    hypothesis_id: str | None = None
    data: dict[str, Any] = Field(default_factory=dict)
    reasoning: str | None = None

    def to_jsonl(self) -> str:
        return json.dumps(self.model_dump(mode="json"), ensure_ascii=False)
