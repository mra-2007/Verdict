"""Command line: verdict demo | run | replay | doctor | stop | resume"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys

STOP_FILE = os.path.join(".verdict", "STOP")
RECORDINGS = os.path.join("demo", "recordings")


def _llm_for_demo(scenario: str, mock: bool, record: bool):
    from .models_llm import ConfigError, MockReplayClient, from_env
    rec = os.path.join(RECORDINGS, f"{scenario}.jsonl")
    if mock:
        if not os.path.exists(rec):
            raise SystemExit(f"No recording at {rec}. Record one first: verdict demo {scenario} --record")
        print(f"[mock mode] replaying recorded AI replies from {rec}; the Judge runs every test for real.\n")
        return MockReplayClient(rec)
    if record:
        os.makedirs(RECORDINGS, exist_ok=True)
        if os.path.exists(rec):
            os.remove(rec)
        os.environ["VERDICT_RECORD"] = rec
        print(f"[record mode] AI replies will be saved to {rec}\n")
    try:
        return from_env(".env")
    except ConfigError as exc:
        if os.path.exists(rec):
            print(f"No model keys configured ({exc}).\nFalling back to mock mode with {rec}.\n")
            return MockReplayClient(rec)
        raise SystemExit(f"CONFIG PROBLEM: {exc}")


def cmd_demo(a) -> int:
    from .agents.livecheck import run_scenario
    llm = _llm_for_demo(a.scenario, a.mock, a.record)
    case_id = f"demo-{a.scenario}" if (a.mock or a.record) else None
    return run_scenario(a.scenario, llm, case_id=case_id)


def cmd_run(a) -> int:
    from .agents.runner import run_case
    from .judge import DockerSandbox, Judge, LocalSandbox
    from .policy import VerdictPolicy
    from .trace import TraceWriter
    from .models import Case
    from .models_llm import from_env
    from .report import FileOutbox, apply_actions
    with open(a.case, encoding="utf-8") as fh:
        case = Case.model_validate(json.load(fh))
    mode = os.environ.get("VERDICT_SANDBOX", "docker").lower()
    judge = None
    if a.repo:
        if mode == "docker" and not DockerSandbox.available():
            raise SystemExit("VERDICT_SANDBOX=docker but Docker is not running. Start Docker, or set "
                             "VERDICT_SANDBOX=local ONLY for repositories you trust.")
        judge = Judge(a.repo, sandbox=DockerSandbox() if mode == "docker" else LocalSandbox())
    trace = TraceWriter(os.path.join("traces", f"{case.case_id}.jsonl"))
    policy = VerdictPolicy(case, sandbox_enabled=judge is not None)
    verdict = run_case(case, from_env(".env"), judge=judge, policy=policy, trace=trace)
    results = apply_actions(verdict, case, policy, FileOutbox(a.outbox), trace)
    print(json.dumps({"status": verdict.status.value, "findings": len(verdict.findings),
                      "labels": verdict.labels, "outbox": results}, indent=1))
    return 0


def cmd_replay(a) -> int:
    from .replay import replay
    print(f"Replaying every experiment for {a.case} with no AI ...\n")
    res = replay(a.case, repo=a.repo, traces_dir=a.traces,
                 progress=lambda r: print(f"  {r['evidence_id']:>4} {r['kind']:<22} {r['outcome'].upper():<9} {r['detail']}"))
    print(f"\n{res.matched} matched, {res.mismatched} mismatched, "
          f"{len(res.rows) - res.matched - res.mismatched} skipped -> {'FACTS CONFIRMED' if res.ok() else 'CHECK MISMATCHES'}")
    return 0 if res.ok() else 1


def cmd_doctor(a) -> int:
    from .judge import DockerSandbox
    from .models_llm import describe_config, load_dotenv
    load_dotenv(".env")
    cfg = describe_config()
    checks = [
        ("Python >= 3.11", sys.version_info >= (3, 11), platform.python_version()),
        ("git installed", shutil.which("git") is not None, shutil.which("git") or "missing"),
        ("pytest importable", _importable("pytest"), ""),
        ("litellm importable", _importable("litellm"), ""),
        ("models configured", bool(cfg["strong"]), f"strong={cfg['strong']} cheap={cfg['cheap']}"),
        ("API keys present", bool(cfg["keys_present"]), ", ".join(cfg["keys_present"]) or "none (mock mode only)"),
        ("Docker (optional)", DockerSandbox.available(), "used for untrusted PR code in live mode"),
        ("mock recordings", os.path.isdir(RECORDINGS), RECORDINGS),
        ("kill switch", not os.path.exists(STOP_FILE), "ACTIVE - run `verdict resume`" if os.path.exists(STOP_FILE) else "off"),
    ]
    for name, ok, detail in checks:
        print(f"  {'OK ' if ok else '-- '} {name:<20} {detail}")
    return 0


def _importable(mod: str) -> bool:
    try:
        __import__(mod)
        return True
    except ImportError:
        return False


def cmd_stop(a) -> int:
    os.makedirs(".verdict", exist_ok=True)
    with open(STOP_FILE, "w") as fh:
        fh.write("stopped by `verdict stop`\n")
    print(f"Kill switch ON ({STOP_FILE}). Running cases stop before their next step.")
    return 0


def cmd_resume(a) -> int:
    if os.path.exists(STOP_FILE):
        os.remove(STOP_FILE)
    print("Kill switch OFF.")
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="verdict", description="Verdict: an AI engineer that only states facts it has proven.")
    sub = p.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("demo", help="run a demo scenario on a throwaway repo")
    d.add_argument("scenario", nargs="?", default="pr", choices=["pr", "build"])
    d.add_argument("--mock", action="store_true", help="replay recorded AI replies (no keys needed)")
    d.add_argument("--record", action="store_true", help="record AI replies for mock mode")
    d.set_defaults(fn=cmd_demo)
    r = sub.add_parser("run", help="run one case from a JSON file")
    r.add_argument("--case", required=True)
    r.add_argument("--repo")
    r.add_argument("--outbox", default="outbox")
    r.set_defaults(fn=cmd_run)
    rp = sub.add_parser("replay", help="re-run every experiment of a case with no AI")
    rp.add_argument("case", help="case id or path to <case>.evidence.json")
    rp.add_argument("--repo")
    rp.add_argument("--traces", default="traces")
    rp.set_defaults(fn=cmd_replay)
    sub.add_parser("doctor", help="check your setup").set_defaults(fn=cmd_doctor)
    sub.add_parser("stop", help="kill switch on").set_defaults(fn=cmd_stop)
    sub.add_parser("resume", help="kill switch off").set_defaults(fn=cmd_resume)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
