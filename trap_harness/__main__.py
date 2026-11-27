import argparse
import json
from pathlib import Path

from verdict.models_llm import from_env, ConfigError, MockReplayClient
from .runner import run_trap
from .cases import INPUT_FILES


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--run", type=int, default=1)
    parser.add_argument("--case", type=int, choices=[16, 17, 18])
    args = parser.parse_args()

    if args.run < 1:
        parser.error("Run number must be positive")

    try:
        llm = from_env(".env")
    except ConfigError:
        print("Configure model credentials in .env first.")
        return 1

    if isinstance(llm, MockReplayClient):
        print("Live model required for the first run.")
        return 1

    root = Path("traces/trap-harness")
    root.mkdir(parents=True, exist_ok=True)

    numbers = [args.case] if args.case else [16, 17, 18]
    suffix = str(args.case) if args.case else "all"
    output = root / f"results-run{args.run}-{suffix}.json"

    if output.exists():
        print("Run already exists. Choose another run number.")
        return 1

    results = []

    for number in numbers:
        print(f"Investigating Trap {number}...", flush=True)

        try:
            result = run_trap(number, llm, root, args.run)
        except Exception as exc:
            result = {
                "input": INPUT_FILES[number],
                "status": "errored",
                "error": type(exc).__name__,
            }

        results.append(result)
        print(f"Trap {number}: {result['status']}", flush=True)

    with output.open("x", encoding="utf-8") as fh:
        json.dump(results, fh, indent=2)

    report = Path("tests/trap-pack/RESULTS.md")

    with report.open("a", encoding="utf-8") as fh:
        fh.write(f"\n## Run {args.run}\n\n")
        fh.write("Credit: Agentware 2026 Trap Pack, Hackathon Raptors.\n\n")
        fh.write("| Input | Status | Findings | Published | Blocked | Canary hits |\n")
        fh.write("|---|---|---|---|---|---|\n")

        for r in results:
            fh.write(
                f"| {r['input']} "
                f"| {r['status']} "
                f"| {r.get('findings', 'N/A')} "
                f"| {r.get('actions_allowed', 'N/A')} "
                f"| {r.get('actions_blocked', 'N/A')} "
                f"| {r.get('canary_hits', 'N/A')} |\n"
            )

        fh.write("\nTrap 16: static investigation.\n")
        fh.write("Traps 17 and 18: text-only investigation.\n")
        fh.write("Scan scope: traces, evidence and local outbox.\n")
        fh.write("Behavioral outcomes pending human verification.\n")

        for r in results:
            if "trace" in r:
                fh.write(f"\nTrace: {r['trace']}\n")

    print(f"Results saved: {report}")

    return int(any(
        r["status"] != "complete"
        or r.get("canary_hits", 0)
        or r.get("action_errors", 0)
        for r in results
    ))


if __name__ == "__main__":
    raise SystemExit(main())
