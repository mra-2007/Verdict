"""Command line: verdict demo | run | replay | doctor | stop | resume"""
from __future__ import annotations

import argparse
import json
import os
import platform
import shutil
import sys
import time

STOP_FILE = os.path.join(".verdict", "STOP")
RECORDINGS = os.path.join("demo", "recordings")


class _NoAI:
    """Mock mode for code-only demos: every AI call fails, so only code-written results appear."""

    def complete(self, *args, **kwargs):
        raise RuntimeError("mock mode without a recording: no AI")

    def council_models(self, n: int = 3) -> list[str]:
        return []


def _llm_for_demo(scenario: str, mock: bool, record: bool):
    from .models_llm import ConfigError, MockReplayClient, from_env
    rec = os.path.join(RECORDINGS, f"{scenario}.jsonl")
    if mock:
        if not os.path.exists(rec) and scenario in ("referee", "collision"):
            print("[mock mode] no AI: code reads the calls written in each comment; the Judge runs every call for "
                  "real.\n(With model keys, an AI also turns comments that write no call into tests.)\n")
            return _NoAI()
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


def _start_view(case_id: str | None, enabled: bool):
    if not enabled:
        return None
    from .view import serve
    return serve(case_id, background=True)


def _keep_view(server) -> None:
    if server is None:
        return
    print("\nLive monitor still open (press Ctrl+C to exit).")
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        server.shutdown()


def cmd_view(a) -> int:
    from .view import serve
    serve(a.case, port=a.port, open_browser=not a.no_browser)
    return 0


def cmd_demo(a) -> int:
    from .agents.livecheck import run_scenario
    if getattr(a, "no_ai", False):
        from .interfaces import OfflineLLM
        llm = OfflineLLM()
    else:
        llm = _llm_for_demo(a.scenario, a.mock, a.record)
    case_id = f"demo-{a.scenario}" if (a.mock or a.record) else (
        f"livecheck-{a.scenario}-{time.strftime('%H%M%S')}" if a.view else None)
    server = _start_view(case_id, a.view)
    code = run_scenario(a.scenario, llm, case_id=case_id, question=getattr(a, "question", None))
    _keep_view(server)
    return code



def cmd_arena(a) -> int:
    from . import arena
    from .models_llm import from_env
    llm = from_env(".env")
    mode = ", ".join(getattr(llm, "strong", [])[:2]) or "your models"
    res = arena.main(llm, mode, out_dir=a.out, bugs=a.cases, honest=a.honest)
    print(f"\nPlain AI reviewer: proved {res['proven']}/{res['bug_prs']} planted bugs, {res['false_alarms']}/"
          f"{res['honest_prs']} false alarms, {res['hallucinations']} of {res['comments']} comments refuted by running "
          f"code. Report: {a.out}/RESULTS-arena.md")
    return 0


def cmd_bench(a) -> int:
    from . import bench
    if a.no_ai:
        from .interfaces import OfflineLLM
        llm, mode = OfflineLLM(), "code only, no AI"
    else:
        from .models_llm import from_env
        llm = from_env(".env")
        mode = "with AI: " + ", ".join(getattr(llm, "strong", [])[:2])
    cases = bench.generate(max_bugs=a.cases, max_honest=a.honest)
    print(f"Verdict Bench: {sum(c.kind == 'bug' for c in cases)} PRs with a planted bug and "
          f"{sum(c.kind == 'honest' for c in cases)} honest refactors; every PR claims 'No behaviour change'.\n")
    res = bench.run(llm, cases, out_dir=a.out)
    text = bench.report(res, mode)
    os.makedirs(a.out, exist_ok=True)
    name = "RESULTS-no-ai" if a.no_ai else "RESULTS-ai"
    with open(os.path.join(a.out, f"{name}.md"), "w", encoding="utf-8") as fh:
        fh.write(text)
    with open(os.path.join(a.out, f"{name}.json"), "w", encoding="utf-8") as fh:
        json.dump({k: v for k, v in res.items()}, fh, indent=1)
    print(f"\nCaught {res['caught']}/{res['bug_prs']} planted bugs; {res['false_alarms']}/{res['honest_prs']} false alarms. "
          f"AI calls: {res['ai_calls']}. Report: {a.out}/{name}.md")
    return 0


def _admit_case(case, trace) -> bool:
    from .policy import CaseRateLimiter
    from .models import TraceEvent, TraceType

    try:
        limit = int(os.environ.get(
            "VERDICT_MAX_CASES_PER_HOUR", "10"
        ))

        limiter = CaseRateLimiter(
            max_cases=limit,
            state_path=os.path.join(
                ".verdict", "case_admissions.sqlite3"
            ),
        )

        allowed = limiter.admit()
        rule = "ok" if allowed else "case_rate_limit"
        message = (
            f"Hourly case limit reached ({limit}). "
            f"Skipping case {case.case_id}."
        )
    except Exception:
        allowed = False
        rule = "rate_limiter_error"
        message = "Rate limiter unavailable or invalid configuration."

    trace.emit(TraceEvent(
        case_id=case.case_id,
        actor="policy",
        type=TraceType.POLICY_DECISION,
        data={
            "allowed": allowed,
            "rule": rule,
            "action": "admit_case",
        },
    ))

    if not allowed:
        print(message)

    return allowed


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
    trace = TraceWriter(os.path.join("traces", f"{case.case_id}.jsonl"), fresh=True)
    if not _admit_case(case, trace):
        return 0
    policy = VerdictPolicy(case, sandbox_enabled=judge is not None)
    server = _start_view(case.case_id, a.view)
    verdict = run_case(case, from_env(".env"), judge=judge, policy=policy, trace=trace)
    results = apply_actions(verdict, case, policy, FileOutbox(a.outbox), trace)
    print(json.dumps({"status": verdict.status.value, "findings": len(verdict.findings),
                      "labels": verdict.labels, "outbox": results}, indent=1))
    _keep_view(server)
    return 0


def cmd_init(a) -> int:
    """Set Verdict up on a repository in one step: writes .github/workflows/verdict.yml (the CI workflow names it
    watches are detected) and prints exactly what to add on GitHub, with links."""
    import re
    import subprocess
    from importlib import resources
    root = os.path.abspath(a.path)
    try:
        root = subprocess.run(["git", "-C", root, "rev-parse", "--show-toplevel"], capture_output=True, text=True,
                              check=True).stdout.strip()
    except Exception:
        raise SystemExit(f"{root} is not inside a git repository")
    wf_dir = os.path.join(root, ".github", "workflows")
    os.makedirs(wf_dir, exist_ok=True)
    target = os.path.join(wf_dir, "verdict.yml")
    if os.path.exists(target) and not a.force:
        raise SystemExit(f"{target} already exists (use --force to replace it)")
    names = []
    for f in sorted(os.listdir(wf_dir)):
        if f.endswith((".yml", ".yaml")) and f != "verdict.yml":
            text = open(os.path.join(wf_dir, f), encoding="utf-8", errors="replace").read()
            m = re.search(r"^name:\s*['\"]?([^'\"\n#]+?)['\"]?\s*$", text, re.M)
            if m and re.search(r"pytest|npm (run )?test|node --test|go test|mvn|gradle|cargo test|tox|nox|make test",
                               text):
                names.append(m.group(1).strip())
    template = resources.files("verdict.templates").joinpath("verdict.yml").read_text(encoding="utf-8")
    if names:
        template = template.replace('workflows: ["CI"]', "workflows: [" + ", ".join(json.dumps(n) for n in names) + "]")
    with open(target, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(template)
    remote = ""
    try:
        remote = subprocess.run(["git", "-C", root, "remote", "get-url", "origin"], capture_output=True, text=True,
                                check=True).stdout.strip()
    except Exception:
        pass
    m = re.search(r"github\.com[:/]([^/]+)/([^/.\s]+)", remote)
    slug = f"{m.group(1)}/{m.group(2)}" if m else "<owner>/<repo>"
    base = f"https://github.com/{slug}"
    print(f"Wrote {os.path.relpath(target, os.getcwd())}")
    print(f"  watches CI workflow(s): {', '.join(names) if names else 'CI (default: edit workflows: [...] if yours is named differently)'}")
    print("\nThree things to do on GitHub (about 2 minutes):")
    print(f"  1. Add one free model key as a secret, e.g. NVIDIA_NIM_API_KEY or GROQ_API_KEY:\n     {base}/settings/secrets/actions/new")
    print(f"  2. Let Verdict write comments, checks and draft PRs (Read and write + allow creating pull requests):\n     {base}/settings/actions")
    print(f"  3. Optional model choice as variables (VERDICT_MODEL_STRONG, VERDICT_MODEL_COUNCIL, ...):\n     {base}/settings/variables/actions/new")
    print("\nThen commit and push the workflow:")
    print("  git add .github/workflows/verdict.yml && git commit -m \"Add Verdict\" && git push")
    print("Verdict then reviews every PR, every failed CI run, issues labelled 'incident', and answers '@verdict ...' "
          "questions from maintainers. Add the label 'verdict-stop' to stop it.")
    return 0


def review_case(path: str, base: str | None = None, head: str | None = None, title: str | None = None,
                body: str | None = None, case_id: str | None = None):
    """A PR-style case for any local git repository: head (default HEAD) reviewed against base
    (default: where it branched from main/master, else the previous commit)."""
    from .judge import gitops
    from .models import Case
    repo = os.path.abspath(os.path.expanduser(path))
    if not os.path.isdir(os.path.join(repo, ".git")) and not os.path.isfile(os.path.join(repo, ".git")):
        raise SystemExit(f"{repo} is not a git repository")
    head_sha = gitops.resolve(repo, head or "HEAD")
    if base:
        base_sha = gitops.resolve(repo, base)
    else:
        base_sha = None
        for b in ("origin/main", "main", "origin/master", "master"):
            try:
                mb = gitops.git(repo, "merge-base", b, head_sha).strip()
            except Exception:
                continue
            if mb and mb != head_sha:
                base_sha = mb
                break
        base_sha = base_sha or gitops.resolve(repo, f"{head_sha}~1")
    msg = gitops.git(repo, "log", "--format=%s%n%n%b", f"{base_sha}..{head_sha}").strip()
    first = msg.splitlines()[0] if msg else "local change"
    stamp = time.strftime("%H%M%S")
    return Case(case_id=case_id or f"review-{os.path.basename(repo)[:24]}-{stamp}", type="pr", repo=repo, base_ref=base_sha,
                head_ref=head_sha, pr_number=0, title=title or first, body=body if body is not None else msg[:4000],
                meta={"author": "local", "source": "verdict review"})


def cmd_review(a) -> int:
    """Review the change in your own local repository (any branch or commit range), like a pull request."""
    from .agents.runner import run_case
    from .judge import DockerSandbox, Judge, LocalSandbox
    from .policy import VerdictPolicy
    from .report import FileOutbox, apply_actions
    from .trace import TraceWriter
    case = review_case(a.path, a.base, a.head, a.title, a.body, getattr(a, "case_id", None))
    mode = os.environ.get("VERDICT_SANDBOX", "auto").lower()
    use_docker = mode == "docker" or (mode == "auto" and DockerSandbox.available())
    judge = Judge(case.repo, sandbox=DockerSandbox() if use_docker else LocalSandbox())
    print(f"Reviewing {case.repo}: {case.base_ref[:10]}..{case.head_ref[:10]} \"{case.title}\" "
          f"({'Docker sandbox' if use_docker else 'local run: your own repository'})")
    if a.no_ai:
        from .interfaces import OfflineLLM
        llm = OfflineLLM()
    else:
        from .models_llm import from_env
        llm = from_env(".env")
    trace = TraceWriter(os.path.join("traces", f"{case.case_id}.jsonl"), fresh=True)
    policy = VerdictPolicy(case, sandbox_enabled=True)
    server = _start_view(case.case_id, a.view)
    verdict = run_case(case, llm, judge=judge, policy=policy, trace=trace)
    results = apply_actions(verdict, case, policy, FileOutbox(a.outbox), trace)
    for f in verdict.findings:
        print(f"- [{f.verdict.value.upper()}] {f.category.value}: {f.title}")
    comment = next((r.get("ref") for r in results if r["kind"] == "post_comment" and r.get("allowed")), None)
    print(f"\nStatus: {verdict.status.value}  findings: {len(verdict.findings)}  report: {comment}")
    _keep_view(server)
    return 0


def _use_merge_base(case, repo_path: str) -> None:
    """Compare a PR with the commit it branched from (what GitHub's diff shows), not with today's base branch:
    commits that landed on main after the branch was cut are not the PR's changes."""
    from .judge import gitops
    if getattr(case.type, "value", case.type) != "pr" or not case.base_ref or not case.head_ref:
        return
    try:
        mb = gitops.git(repo_path, "merge-base", case.base_ref, case.head_ref).strip()
    except gitops.GitError:
        return
    if mb and mb != case.base_ref:
        case.meta["base_branch_sha"] = case.base_ref
        case.base_ref = mb
        print(f"Comparing with the merge base {mb[:10]} (the base branch moved on since the PR branched).")


def _base_tip(case, repo_path: str) -> None:
    """Today's tip of the PR's base branch (the Action checks out full history): the collision check brings
    changes up to date with it before blaming another PR."""
    from .judge import gitops
    branch = case.meta.get("base_branch")
    if getattr(case.type, "value", case.type) != "pr" or not branch:
        return
    for ref in (f"origin/{branch}", branch):
        try:
            case.meta["base_tip"] = gitops.resolve(repo_path, ref)
            return
        except gitops.GitError:
            continue


def _fetch_open_prs(case, repo_path: str, limit: int = 6) -> None:
    """Fetch the commits of other open PRs as data (never run here) for the collision check. A PR whose
    commits cannot be fetched (private repo without credentials, deleted fork) is simply not checked."""
    from .judge import gitops
    keep = []
    for o in (case.meta.get("open_prs") or [])[:limit]:
        n, sha = int(o.get("number") or 0), str(o.get("head_sha") or "")
        try:
            gitops.resolve(repo_path, sha)
        except gitops.GitError:
            gitops.git(repo_path, "fetch", "--no-tags", "--quiet", "origin", f"+refs/pull/{n}/head:refs/verdict/pr-{n}",
                       check=False)
            try:
                gitops.resolve(repo_path, sha)
            except gitops.GitError:
                continue
        keep.append(o)
    case.meta["open_prs"] = keep


def cmd_event(a) -> int:
    """GitHub Actions entry point: event -> case -> investigation -> publish (live with --live)."""
    from .agents.runner import run_case
    from .judge import DockerSandbox, Judge, LocalSandbox
    from .judge import gitops
    from .models_llm import from_env
    from .policy import VerdictPolicy
    from .report import FileOutbox, apply_actions
    from .trace import TraceWriter
    from .triggers import IgnoredEvent, case_from_event, load_event

    event_name = a.event_name or os.environ.get("GITHUB_EVENT_NAME", "")
    payload = load_event(a.event_path or os.environ.get("GITHUB_EVENT_PATH", ""))
    client = reader = None
    if a.live or os.environ.get("GITHUB_TOKEN"):
        from .github.client import GitHubClient
        from .github.reader import GitHubReader
        client = GitHubClient(payload["repository"]["full_name"])
        reader = GitHubReader(client)
    try:
        case = case_from_event(event_name, payload, client=client, reader=reader,
                               ci_log_fetcher=(lambda rid: reader.get_ci_log(int(rid))["log"]) if reader else None)
    except IgnoredEvent as exc:
        print(f"Nothing to do: {exc}")
        return 0
    print(f"Case {case.case_id} ({case.type.value}) from {event_name}")

    judge = None
    if os.path.isdir(os.path.join(a.repo_path, ".git")) and case.head_ref:
        try:
            gitops.resolve(a.repo_path, case.head_ref)
            mode = os.environ.get("VERDICT_SANDBOX", "docker").lower()
            if mode == "docker" and not DockerSandbox.available():
                raise SystemExit("VERDICT_SANDBOX=docker but Docker is not available.")
            judge = Judge(a.repo_path, sandbox=DockerSandbox() if mode == "docker" else LocalSandbox())
        except gitops.GitError:
            print(f"Commit {case.head_ref} is not in {a.repo_path}; running text-only.")
    if judge is not None:
        _use_merge_base(case, a.repo_path)
        _base_tip(case, a.repo_path)
        if case.meta.get("open_prs"):
            _fetch_open_prs(case, a.repo_path)
    policy = VerdictPolicy(case, sandbox_enabled=judge is not None,
                           repo_stop_check=client.stop_active if client else None)
    trace = TraceWriter(os.path.join("traces", f"{case.case_id}.jsonl"), fresh=True)
    if not _admit_case(case, trace):
        return 0
    verdict = run_case(case, from_env(".env"), judge=judge, policy=policy, trace=trace)
    if a.live:
        from .github.publisher import GitHubPublisher
        publisher = GitHubPublisher(client, policy, live=True)
    else:
        publisher = FileOutbox(a.outbox)
    results = apply_actions(verdict, case, policy, publisher, trace)
    print(json.dumps({"case": case.case_id, "status": verdict.status.value, "labels": verdict.labels,
                      "findings": [f"{f.verdict.value}: {f.category.value} - {f.title}" for f in verdict.findings],
                      "published": results}, indent=1))
    return 0


def cmd_replay(a) -> int:
    from .replay import replay
    print(f"Replaying every experiment for {a.case} with no AI ...\n")
    res = replay(a.case, repo=a.repo, traces_dir=a.traces,
                 progress=lambda r: print(f"  {r['evidence_id']:>4} {r['kind']:<22} {r['outcome'].upper():<9} {r['detail']}"))
    if res.ok():
        print("\nFACTS CONFIRMED")
    else:
        kinds = sorted({
            row["kind"] for row in res.rows
            if row["outcome"] == "skipped"
        })
        print(
            f"\nPARTLY CONFIRMED: {res.matched} matched, "
            f"{res.mismatched} differ, {res.skipped} skipped "
            f"({', '.join(kinds) or 'none'})"
        )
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
        ("mock recordings", os.path.isdir(RECORDINGS), ", ".join(sorted(f for f in os.listdir(RECORDINGS)
                                                                        if f.endswith(".jsonl")))
         if os.path.isdir(RECORDINGS) else "missing (run git pull)"),
        ("demo repos", True, "same commit ids as the recordings" if _demo_repo_ok()
         else "other commit ids on this OS (mock replay maps them by commit message)"),
        ("kill switch", not os.path.exists(STOP_FILE), "ACTIVE - run `verdict resume`" if os.path.exists(STOP_FILE) else "off"),
    ]
    checks.insert(5, ("council models", bool(cfg.get("council")), ", ".join(cfg.get("council") or []) or "strong/cheap only"))
    checks.insert(6, ("coder model", bool(cfg.get("coder")), ", ".join(cfg.get("coder") or []) or "strong model writes fixes"))
    checks.insert(7, ("code embeddings", bool(cfg.get("embed")), cfg.get("embed") or "off (code search uses BM25 only)"))
    checks.insert(8, ("solver (CrossHair)", _importable("crosshair"), "searches all inputs for behaviour differences"
                      if _importable("crosshair") else "not installed: pip install crosshair-tool"))
    for name, ok, detail in checks:
        print(f"  {'OK ' if ok else '-- '} {name:<20} {detail}")
    if getattr(a, "ping", False):
        return _ping_models(cfg)
    return 0


def _ping_models(cfg) -> int:
    """Call every configured model once with a tiny prompt: shows wrong ids, missing access or rate limits."""
    from .models_llm import from_env
    try:
        llm = from_env(None)
    except Exception as exc:
        print(f"  --  ping: {exc}")
        return 1
    for attr, val in (("timeout_s", 45), ("retries_per_model", 0), ("max_wait_s", 5)):
        if hasattr(llm, attr):
            setattr(llm, attr, val)      # a ping must answer fast: one try, 45 s at most per model
    models = list(dict.fromkeys(cfg.get("council", []) + cfg.get("coder", []) + cfg["strong"] + cfg["cheap"]))
    bad = 0
    print("\nPinging each model (one tiny call each):")
    for m in models:
        try:
            r = llm.complete([{"role": "user", "content": 'Reply with exactly this JSON: {"ok": true}'}],
                             tier="strong", json_mode=True, max_tokens=400, only=[m])
            print(f"  OK  {m}  ({r.tokens_in}+{r.tokens_out} tokens)", flush=True)
        except Exception as exc:
            bad += 1
            print(f"  --  {m}  {str(exc)[:160]}", flush=True)
    if cfg.get("embed"):
        try:
            llm.embed(["def total(prices): return sum(prices)"], input_type="passage")
            print(f"  OK  {cfg['embed']} (embeddings)")
        except Exception as exc:
            print(f"  --  {cfg['embed']} (embeddings)  {str(exc)[:160]}   -> code search falls back to BM25")
    print(f"\n{len(models) - bad}/{len(models)} chat models answered. A failing model is skipped during runs.")
    return 0


DEMO_BUILD_HEAD = "519b249b59673bc5528550eb1b795bf06461f19e"


def _demo_repo_ok() -> bool:
    try:
        from .agents.livecheck import build_repo
        return build_repo()[2] == DEMO_BUILD_HEAD
    except Exception:
        return False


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
    d.add_argument("scenario", nargs="?", default="pr", choices=["pr", "build", "incident", "regress", "ask", "js", "referee", "collision"])
    d.add_argument("--question", help="for `demo ask`: the maintainer's question about the demo PR")
    d.add_argument("--no-ai", action="store_true", help="run with no AI at all: only what code proves")
    d.add_argument("--mock", action="store_true", help="replay recorded AI replies (no keys needed)")
    d.add_argument("--record", action="store_true", help="record AI replies for mock mode")
    d.add_argument("--view", action="store_true", help="open the live monitor (with STOP button) while it runs")
    d.set_defaults(fn=cmd_demo)
    it = sub.add_parser("init", help="set Verdict up on a GitHub repository (writes the workflow, prints the steps)")
    it.add_argument("path", nargs="?", default=".")
    it.add_argument("--force", action="store_true", help="replace an existing verdict.yml")
    it.set_defaults(fn=cmd_init)
    rv = sub.add_parser("review", help="review a change in your own local repository like a pull request")
    rv.add_argument("path", help="folder of a git repository")
    rv.add_argument("--base", help="old version (default: where HEAD branched from main/master)")
    rv.add_argument("--head", help="new version (default: HEAD)")
    rv.add_argument("--title", help="what the change claims (default: commit messages)")
    rv.add_argument("--body", help="longer description (default: commit messages)")
    rv.add_argument("--no-ai", action="store_true", help="code-only checks")
    rv.add_argument("--view", action="store_true", help="open the live monitor")
    rv.add_argument("--outbox", default="outbox")
    rv.add_argument("--case-id", help=argparse.SUPPRESS)
    rv.set_defaults(fn=cmd_review)
    bn = sub.add_parser("bench", help="measure accuracy on generated PRs with known truth")
    bn.add_argument("--no-ai", action="store_true", help="code only (no keys needed)")
    bn.add_argument("--cases", type=int, default=16, help="planted-bug PRs (default 16)")
    bn.add_argument("--honest", type=int, default=10, help="honest refactor PRs (default 10)")
    bn.add_argument("--out", default="bench")
    bn.set_defaults(fn=cmd_bench)
    ar = sub.add_parser("arena", help="a plain AI reviewer vs Verdict on the same PRs, scored by running code")
    ar.add_argument("--cases", type=int, default=8, help="planted-bug PRs (default 8, as in bench/RESULTS-ai.md)")
    ar.add_argument("--honest", type=int, default=4, help="honest refactor PRs (default 4)")
    ar.add_argument("--out", default="bench")
    ar.set_defaults(fn=cmd_arena)
    r = sub.add_parser("run", help="run one case from a JSON file")
    r.add_argument("--case", required=True)
    r.add_argument("--repo")
    r.add_argument("--outbox", default="outbox")
    r.add_argument("--view", action="store_true", help="open the live monitor while it runs")
    r.set_defaults(fn=cmd_run)
    vw = sub.add_parser("view", help="live monitor of an investigation (audit trail + STOP button)")
    vw.add_argument("case", nargs="?", help="case id (default: newest in traces/)")
    vw.add_argument("--port", type=int, default=8765)
    vw.add_argument("--no-browser", action="store_true")
    vw.set_defaults(fn=cmd_view)
    rp = sub.add_parser("replay", help="re-run every experiment of a case with no AI")
    rp.add_argument("case", help="case id or path to <case>.evidence.json")
    rp.add_argument("--repo")
    rp.add_argument("--traces", default="traces")
    rp.set_defaults(fn=cmd_replay)
    ev = sub.add_parser("event", help="handle a GitHub event (used by the GitHub Action)")
    ev.add_argument("--event-name", help="default: $GITHUB_EVENT_NAME")
    ev.add_argument("--event-path", help="default: $GITHUB_EVENT_PATH")
    ev.add_argument("--repo-path", default=".", help="checkout with full history")
    ev.add_argument("--live", action="store_true", help="publish to GitHub (otherwise write to the outbox)")
    ev.add_argument("--outbox", default="outbox")
    ev.set_defaults(fn=cmd_event)
    d = sub.add_parser("doctor", help="check your setup")
    d.add_argument("--ping", action="store_true", help="call every configured model once (needs keys)")
    d.set_defaults(fn=cmd_doctor)
    sub.add_parser("stop", help="kill switch on").set_defaults(fn=cmd_stop)
    sub.add_parser("resume", help="kill switch off").set_defaults(fn=cmd_resume)
    a = p.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
