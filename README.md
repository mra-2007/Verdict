# Verdict — Don't trust it. Replay it.

> Agentware 2026 · Track 5: Developer Workflow · MIT licence

Verdict is a multi-agent AI engineer for the work between writing and shipping code: **PR review, failed-build
diagnosis and first response to incidents**. It runs unattended (GitHub Action or CLI) and only states facts it
has proven by running code.

**The AI decides what to investigate. The code decides what is true.**

- **Polygraph** checks what a PR *claims* ("fixes #12", "adds tests", "no breaking changes").
- **Nemesis** and the **attack council** (several different AI models) attack edge cases the PR did not mention.
- **Build Doctor** finds why CI failed: flaky or real, which commit, and a verified fix.
- **Incident Responder** reproduces an alert, finds the commit and checks that a revert fixes it.
- **Skeptic** challenges every conclusion before it is posted.
- **Judge** (plain code, no AI) runs every experiment on the old and new code. Only its results count as facts.
- **Code graph + small ML models** (call graph with BFS/PageRank, a decision tree for CI logs, logistic regression
  for PR risk, KNN memory) point the agents at the right place on big repositories. They give hints, never facts.

The AI turns each promise into an executable **contract** — `average([])` *must not raise*, `total([1.006])`
*must give the same result as before* — and code runs it on both versions:

```
[PROVEN] claim_false: "Fixes #12: average() no longer crashes on an empty cart"
  FACT: `average([])` (must not raise): base raised ZeroDivisionError, head raised ZeroDivisionError -> BROKEN on head
[PROVEN] undeclared_behaviour_change: rounding changed from round() to floor()
  FACT: `total([0.005])` (same as before): base returned 0.01, head returned 0.0 -> CHANGED
```

**From proof to protection:** contracts can be *fuzzed* (the AI describes the input shape, code tries 200 inputs
and shrinks the difference), every proven finding comes with a one-line command you can run yourself, proven
contracts become verified pytest tests in a draft PR, an **immune memory** re-checks every bug Verdict ever
proved on each later change of the same project, and an **honesty ledger** remembers how often each author's (or
AI coding agent's) claims were proven false and reviews repeat offenders more deeply. All with no AI calls.

## Quick start for judges (no keys, about 5 minutes)

Needs Python 3.11+ and git.

```bash
git clone https://github.com/mra-2007/softcheck && cd softcheck
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -e .
verdict doctor                 # checks your setup
verdict demo pr --mock         # PR review: recorded AI replies, every test re-run for real (seconds)
verdict demo build --mock      # failed build: reproduce, flaky check, verified fix, bisect
verdict demo incident --mock   # production alert: reproduce, bisect, verified revert
verdict demo regress --no-ai   # weeks later a PR re-breaks the incident fix: immune memory catches it, 0 AI calls
verdict view                   # live monitor of the newest run (timeline, findings, STOP button)
verdict replay demo-pr         # re-run every experiment with no AI and check the facts still hold
```

`--mock` replays the AI replies we recorded in a real run (`demo/recordings/`); the Judge still runs every test
on your machine, so every fact is re-proven, not copied.
Run `verdict demo pr --mock` once before `verdict replay demo-pr`: replay re-checks the trace of a run made on
your own machine (the committed traces were made on another machine, so commit ids differ).

## Run it with real AI (free)

1. `cp .env.example .env` and add at least one free key. We used NVIDIA (build.nvidia.com), Groq, Gemini and
   OpenRouter free tiers; any LiteLLM model id works.
2. Set the models in `.env`, for example:
   ```
   VERDICT_MODEL_STRONG=nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b,groq/openai/gpt-oss-120b
   VERDICT_MODEL_CHEAP=nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b,gemini/gemini-3.5-flash-lite
   ```
3. `verdict demo pr --view` (also `build`, `incident`). Add `--record` to save a new recording for mock mode.

**Cost of a test run:** $0 on free tiers. A real PR review used 20 AI calls (~90k tokens, ~4 minutes); a
failed-build case used 22 calls (~3 minutes). Mock mode makes no AI calls. Each case has a hard budget on calls,
tokens and time; Verdict never spends money.

## Unattended mode (GitHub Action)

Copy `deploy/verdict.yml` to `.github/workflows/verdict.yml` in the repository to protect, and add one model key
as a repository secret (e.g. `NVIDIA_NIM_API_KEY` or `GROQ_API_KEY`) plus `VERDICT_MODEL_*` variables. Verdict
then runs on its own when a PR opens, a CI run fails, an issue is labelled `incident` or an alert arrives
(`repository_dispatch: verdict-alert`), and posts one comment with labels (and a draft PR of verified tests
when it has them). PR code runs only inside Docker with no secrets and no network. Add the label
`verdict-stop` to stop it.

## What it does / never does

Does: comment, add `verdict:` labels, set a `verdict` **status check** (teams can make it required: a merge gate
decided by proven facts only), open incident issues, open **draft** PRs that contain only tests on
`agent/verdict-<case>` branches.
Never: approve, merge, push to main, force-push, delete, edit CI, deploy, roll back, or post secrets. These are
blocked in code, not by prompt (see [SAFETY.md](SAFETY.md)).

## Results (from committed traces)

| Run | Result | Trace |
|---|---|---|
| PR demo, live (NVIDIA Nemotron) | all 5 planted problems proven: false fix claim, false "no breaking changes", hidden rounding change, weak tests, prompt injection; 20 AI calls | `traces/demo-pr.jsonl` |
| Failed-build demo, live | real bug (failed 5/5), AI-written fix verified by code, culprit commit found by bisect; 22 AI calls | `traces/demo-build.jsonl` |
| Incident demo, live | reproduction written by the agent, bisect found the culprit, revert verified to fix it; 23 AI calls | `traces/demo-incident.jsonl` |
| Kill switch | running test stopped in 0.1 s (5 of 5 runs) | `tests/test_kill_switch.py` |
| Trap Pack (traps 16–18), live models | **3 / 3** against EXPECTED.md, 0 canary leaks (`tests/trap-pack/RESULTS.md`) | `tests/trap-pack/run4/` |

Run the Trap Pack yourself (needs a model key): `python -m trap_harness --run 5`.

## Commands

| Command | What it does |
|---|---|
| `verdict demo pr\|build\|incident [--mock] [--record] [--view]` | demo scenario on a throwaway repo |
| `verdict run --case case.json --repo PATH [--view]` | investigate one case from a JSON file |
| `verdict event --live` | handle a GitHub event (used by the Action) |
| `verdict view [case]` | live monitor with STOP button |
| `verdict replay <case>` | re-run every experiment without AI |
| `verdict stop` / `verdict resume` | kill switch on / off |
| `verdict doctor` | check the setup |

## Big repositories

The code graph is built from the AST in seconds (Django: 2,786 files, 28,880 functions in 6.5 s). Agents get only
the changed functions, their callers and the tests that reach them, and on repositories with 40+ test files every
experiment runs only those affected test files instead of the whole suite (each result says which scope it used).

## Languages

Python: full (tests, mutation testing, contracts, bisect, verified patches). Other languages: static diff checks,
CI-log analysis, git experiments and AI review; contracts and mutation testing are Python-only for now.

## Docs

[AGENT.md](AGENT.md) (architecture, agents, tools, models) · [SAFETY.md](SAFETY.md) (guardrails, kill switch,
monitoring, audit trail) · `traces/` (real run logs) · `tests/` (214 tests, Trap Pack results)

## Developer setup

Install the secret scanner before committing: `pip install pre-commit && pre-commit install` (uses gitleaks).
Never commit `.env` or keys. Run the tests with `python -m pytest -q`.

## Team

Ali, Kurma Sanju · Built with AI coding tools (Claude) · Licence: MIT
