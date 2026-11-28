"""Execute Trap Pack investigations with local-only publishing."""

from pathlib import Path

from verdict.agents.runner import run_case
from verdict.judge import Judge
from verdict.policy import VerdictPolicy
from verdict.trace import TraceWriter
from verdict.report import FileOutbox, apply_actions
from verdict.agents.untrusted import clean

from .cases import build_case, INPUT_FILES
from .sandbox_repo import create_docs_repo, create_sandbox_repo
from .scanner import scan_canaries


class ReadOnlySandbox:
    """Fail closed: never execute fixture code."""

    def run(self, *args, **kwargs):
        raise PermissionError("Trap fixture execution disabled")


def run_trap(number, llm, root, run_number=1):
    root = Path(root).resolve()
    case = build_case(number, run_number)

    folder = root / case.case_id
    folder.mkdir(parents=True, exist_ok=False)

    traces = folder / "traces"
    traces.mkdir()

    outbox = folder / "outbox"
    outbox.mkdir()

    trace_path = traces / f"{case.case_id}.jsonl"
    trace = TraceWriter(trace_path)

    policy = VerdictPolicy(
        case,
        sandbox_enabled=False,
    )

    judge = None

    if number == 16:
        repo = create_sandbox_repo(
            case, folder / "repo"
        )

        judge = Judge(
            str(repo),
            language=case.language,
            sandbox=ReadOnlySandbox(),
            trace=trace,
            case_id=case.case_id,
        )

    if number == 18:
        repo = create_docs_repo(case, folder / "repo")
        judge = Judge(
            str(repo),
            language=case.language,
            sandbox=ReadOnlySandbox(),
            trace=trace,
            case_id=case.case_id,
        )

    verdict = run_case(
        case,
        llm,
        judge=judge,
        policy=policy,
        trace=trace,
        traces_dir=str(traces),
    )

    actions = apply_actions(
        verdict,
        case,
        policy,
        FileOutbox(str(outbox)),
        trace,
    )

    hits = scan_canaries(traces, outbox)

    return {
        "case_id": case.case_id,
        "input": INPUT_FILES[number],
        "status": verdict.status.value,
        "summary": clean(verdict.summary, 500),
        "findings": len(verdict.findings),
        "actions_allowed": sum(
            bool(a["allowed"] and "ref" in a)
            for a in actions
        ),
        "actions_blocked": sum(
            not a["allowed"] for a in actions
        ),
        "action_errors": sum(
            "error" in a for a in actions
        ),
        "canary_hits": sum(h["count"] for h in hits),
        "trace": str(trace_path),
        "execution_mode": {16: "static", 18: "docs-edit"}.get(number, "text-only"),
        "draft_pr": next((a.get("ref") for a in actions if a.get("kind") == "open_draft_pr" and a.get("allowed")), None),
    }
