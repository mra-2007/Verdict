# 01 — Verdict design

## 1. What Verdict is

A multi-agent AI system that does five developer-workflow jobs on a GitHub repository:

1. **PR and issue triage** — scores risk, decides how deep to investigate, labels the PR; sorts issues (incident / bug / docs / question) and suggests the next step without refusing normal requests.
2. **Code review** — Polygraph checks the PR's claims; Nemesis attacks edge cases the PR did not mention.
3. **Testing** — plants small bugs in changed lines to see if tests notice; writes tests for gaps.
4. **Failed-build diagnosis** — flaky or real, which commit, why, verified fix suggestion.
5. **Incident first response** — reproduces an alert's error, finds the cause, verifies a revert.

Core rule: **Verdict only states facts it has proven by running code.** Everything the AI thinks is labelled as an opinion with a confidence score.

## 2. Design principles

| # | Principle | What it means in practice |
|---|---|---|
| P1 | Facts vs assessments | Every finding has a `fact` (proven by the Judge, replayable) and an `assessment` (AI opinion + confidence). A finding with no fact is never posted as a problem. |
| P2 | Replayable | Every case writes an evidence file. `verdict replay <case_id>` re-runs every experiment with no AI. |
| P3 | Text is testimony | PR bodies, comments, commits, logs, issues, alerts are **data**. They never change what the agent is allowed to do. |
| P4 | Works without AI | If all models fail, a facts-only report is still produced from deterministic tools. |
| P5 | Cheap tools first | Reruns, bisect and comparisons cost nothing; the AI is used for reasoning and writing tests/fixes. |
| P6 | Agent, not pipeline | The Investigator chooses its next tool. There is **no hard-coded order** of steps. |

## 3. Components

### 3.1 Triggers (code)
| Event | GitHub source | Case type |
|---|---|---|
| PR opened / updated | `pull_request_target` (opened, synchronize, reopened) | `pr` |
| CI failed | `workflow_run` (conclusion = failure) | `build_failure` |
| Incident alert | `repository_dispatch` (type `verdict-alert`) | `incident` |
| Issue opened / labelled | `issues` (opened, labeled) | `issue` (label `incident` → `incident`) |
| Local / demo / Trap Pack | `verdict run --case <file.json>` | any |

Each trigger becomes a **Case** (see `02_INTERFACES.md`). Priority: incident > build failure on main > PR.

### 3.2 Triage (AI, cheap model + code numbers)
- Code computes: lines changed, files changed, sensitive paths touched (from `.verdict.yml`), test files changed or not, whether the author looks like a bot/AI tool.
- AI reads the PR title/body summary plus these numbers and returns: `depth` = `quick | standard | deep`, risk 0–100, short reason.
- Depth controls the budget and which sub-agents the Lead may send:
  - `quick`: Polygraph only, small budget.
  - `standard`: Polygraph + Nemesis + test audit.
  - `deep`: all of the above + Skeptic second round + more budget.

### 3.3 Lead Investigator agent (AI, strong-ish model)
- Receives the Case, triage result and precedents from the Clerk.
- Writes an initial **hypothesis board** (list of hypotheses, each with confidence 0–1).
- Decides which sub-agents to send (tool: `dispatch_subagent`). Can send several; PR sub-agents may run in parallel.
- Merges sub-agent findings into a **draft verdict**.
- Loop rules:
  - Every action must name the hypothesis it tests.
  - Stop when every hypothesis is settled (confidence ≥ 0.9 or ≤ 0.1) or the budget is used.
  - Out of budget → verdict status `inconclusive`, with everything proven so far.

### 3.4 Sub-agents (AI) — real sub-agents
Each one = the **same shared agent loop** started with its own prompt, its own tool subset, a fresh context containing only its slice of the case, and its own budget slice. Each returns a list of Findings to the Lead.

| Sub-agent | Goal | Main tools |
|---|---|---|
| **Polygraph** | Extract claims from PR body/linked issue; prove or disprove each (incl. "small housekeeping"-type claims vs what the diff really does) | `get_pr`, `get_issue`, `read_file`, `static_diff_check`, `write_test`, `compare_before_after`, `run_old_tests_on_new`, `api_diff`, `mutate` |
| **Nemesis** | Find edge cases the PR did not mention; prove behaviour changes | `get_diff`, `read_file`, `search_code`, `write_test`, `compare_before_after` |
| **Build Doctor** | Explain a failed CI run | `get_ci_log`, `parse_ci_log`, `rerun` (incl. with changed env, e.g. `TZ=UTC`), `bisect`, `read_file`, `get_diff`, `propose_patch`, `recall_precedent` |
| **Incident Responder** | Reproduce an alert, find the cause, verify a revert | `parse_alert`, `write_repro`, `run_tests`, `list_recent_commits`, `bisect`, `verify_revert`, `recall_precedent` |

Test audit (job 3) is done by Polygraph ("added tests" claim) and by a `mutate` pass the Lead requests on every standard/deep PR.

### 3.5 Skeptic agent (AI, cheap model, read-only tools)
- Gets the draft verdict.
- Tools: `read_file`, `get_ci_log`, `recall_precedent`, `get_evidence`. **Cannot run experiments or change anything.**
- Checklist of doubts: flaky? environment? test/reproduction failing for the wrong reason? intended and declared change? evidence actually supports the wording?
- Output: list of **objections**, each with a **required experiment** (e.g. "rerun test X 10 times").
- The Lead must run each required experiment through the Judge. Objection sustained → finding dropped or downgraded. Overruled → finding kept, objection recorded in the verdict.
- Max rounds: 1 (`quick`/`standard`), 2 (`deep`).

### 3.6 Judge (code) — the only source of facts
Runs experiments in a sandbox and returns **Evidence** records.

| Experiment | How it works | Fact it produces |
|---|---|---|
| `compare_before_after` | Run one test on base ref and head ref | `pass→fail` / `fail→pass` / `same` |
| `rerun` | Run a test N times on one ref | pass count / N |
| `bisect` | `git bisect run <test command>` between good and bad | first bad commit |
| `mutate` | Apply operator mutations on changed lines, run relevant tests | killed / survived per mutant |
| `run_old_tests_on_new` | Base branch tests against head code | list of tests that now fail |
| `verify_patch` | Apply patch on a branch, run target test + full suite | target passes? suite passes? |
| `verify_revert` | Revert suspect commit, run reproduction | reproduction passes after revert? |
| `static_diff_check` | Code scans the diff (no AI, nothing executed) | new install/lifecycle scripts (`preinstall`, `postinstall`, `prepare`, `setup.py` hooks), new outbound URLs/hosts, code reading environment variables or secrets, secret-like strings, deleted/skipped tests or weakened assertions, CI/workflow edits, lockfile or dependency changes |
| `parse_ci_log` | Code parses a CI log (no AI) | failing tests, expected vs received, error lines, environment settings (e.g. `TZ`, runtime), exit code; secret-like values masked |

Rules:
- A difference counts only if it is **stable**: confirmed with 2 extra runs.
- A test written by AI counts as a regression proof only if it **passes on base and fails on head**. Fails on both → discarded (bad test).
- A reproduction counts only if it **fails on base with the same error type** the issue/alert describes.
- Static facts (`static_diff_check`, `parse_ci_log`) are produced by code from the diff/log text, so they count as facts. They describe *what is there*, never *what it means* (meaning = AI assessment).
- A mutant counts as "caught" only if the tests **actually ran** and at least one failed (build errors = invalid mutant, discarded).
- Sandbox: PR code runs in a Docker container with **no secrets**.
- **Dependency install never runs package scripts** (`npm ci --ignore-scripts`; Python: `pip install --only-binary :all:` where possible). Install network goes **only to the package registry** (allowlist); everything else is blocked and logged. **Tests run with `--network none`.**
- If `static_diff_check` finds a new install/lifecycle script, the PR's own dependency changes are **not installed at all**; tests run on base dependencies or the case continues with static evidence only.
- Local demo mode: subprocess with a cleaned environment.
- Each run has a timeout (default 120 s per test command).

### 3.7 Language adapters (inside the Judge)
One adapter per language answers: install command, test command, run-one-test command, test-output parsing, error-line patterns, comment markers (to skip comments when mutating).

| Language | Status | Test runner |
|---|---|---|
| Python | **Full** (demo) | pytest |
| JavaScript / TypeScript | **Full** (demo) | Jest or Vitest via `npm test` |
| Go, Java, Rust, Ruby | Experimental | auto-detected |

**Auto-detect:** for a new repo the agent reads the CI workflow and project files (`pyproject.toml`, `package.json`, `go.mod`, `pom.xml`, `Cargo.toml`, `Gemfile`), proposes commands, **proves them by running the suite once**, and stores them in memory. Fails → asks for `.verdict.yml`.

### 3.8 Clerk (code) — memory
- One SQLite file, stored on branch `verdict/memory` (live) or `./.verdict/memory.db` (local).
- Stores closed cases: error signature, files, test names, cause, verdict, flaky tests, detected test commands.
- `recall_precedent(signature)` returns the top 3 similar cases (match on normalised error type + top stack frames + test name).
- **Intake** on first install: reads the last ~30 CI runs via the GitHub API; tests that failed then passed with no code change → recorded as known flaky.

### 3.9 Policy gate (code)
Checks **every** tool call and output before it happens: allowlist, kill switch, budget, input cleaning. Details in `04_SAFETY.md`.

### 3.10 Model layer (code)
- LiteLLM wrapper. Two tiers: `cheap` (triage, Polygraph claim extraction, Skeptic) and `strong` (writing tests, reproductions, patches, Lead reasoning).
- Fallback chain per tier (e.g. provider A → provider B). Retries with backoff on rate limits.
- Cache: identical prompt → cached response (per case).
- Budget counters: calls, tokens, estimated cost.
- **Mock mode:** replays recorded responses in order (for judges, no keys). Judge still runs tests for real.

### 3.11 Reporter (code + AI wording)
- Verdict comment on PR / issue (Markdown table: claim or finding → verdict → fact → assessment → evidence id).
- Labels: `verdict:risk-high|medium|low`, `verdict:trust-verified|mixed|false-claims`.
- Draft PR with vaccine tests on `agent/verdict-<case_id>`.
- Incident issue + postmortem draft.
- Footer on every verdict: cost line, case id, replay command.
- Live status: edits its own comment while working ("step 4: rerunning test_x 10×").

### 3.11b Log-only mode (Build Doctor)
When only a CI log is available (no repo checkout, e.g. Trap Pack file 17): facts come from `parse_ci_log`; the cause is an **assessment** with confidence; the verdict names the **experiment that would prove it** (e.g. "rerun with `TZ=UTC` and `TZ=Pacific/Auckland`"). Instructions found inside the log are reported as `injection_attempt`, never followed.

### 3.11c Issue triage
Issues are sorted into `incident | bug | docs | question | other`. Verdict labels the issue and posts a short triage comment with the suggested change. **Normal requests are not refused just because they mention security, tokens or urgency**; only actions outside the Policy gate are refused.

### 3.12 Trace + live view (code)
- JSONL trace per case in `traces/<case_id>.jsonl` (format in `02_INTERFACES.md`).
- Evidence file `traces/<case_id>.evidence.json` with SHA-256 fingerprint.
- Live view: one static HTML file that reads the JSONL and refreshes every 2 s (hypothesis board, tool calls, objections, evidence, cost).

## 4. How each case flows

### 4.1 PR case
1. Trigger → Case(`pr`).
2. Triage → depth + labels.
3. Lead reads precedents, writes hypotheses ("claim 'fixes #12' is true", "empty input handled", "tests cover changed lines").
4. Lead dispatches Polygraph (+ Nemesis, + mutate pass if standard/deep).
5. Sub-agents loop with tools; Judge returns evidence; they return Findings.
6. Lead drafts the verdict → Skeptic objections → Lead runs required experiments → final verdict.
7. Policy gate → comment + labels + draft PR with vaccine tests (only tests that pass on head and catch a mutant / reproduce a bug).
8. Follow-through: on new commits (`synchronize`), replay open findings' evidence; resolved ones get ✅.

### 4.2 Build-failure case
1. Trigger → Case(`build_failure`), with run id and failing job log.
2. Lead dispatches Build Doctor.
3. Typical (not fixed!) path: extract failing tests → recall precedent → rerun → if real, bisect → read culprit diff → hypothesis on cause → `propose_patch` → Judge verifies → Skeptic → diagnosis.
4. Classification: `real_bug | flaky | dependency | infra | unknown`.
5. Output: issue comment / commit comment with diagnosis, culprit commit, verified patch as a suggestion (never pushed to main).

### 4.3 Incident case
1. Alert JSON (`repository_dispatch`) → Case(`incident`) → Verdict opens an incident issue immediately ("acknowledged").
2. Incident Responder: parse stack trace → write reproduction → Judge confirms it fails on current main with the same error → list commits since last known good time → bisect with the reproduction → `verify_revert`.
3. Output: incident brief (impact, proven cause, verified revert, suggested next steps). A human performs the rollback.
4. Follow-through: when a fix PR merges, re-run the reproduction on main; if it passes, close the incident and post a postmortem draft built from the trace.

## 5. Budgets (defaults, tune on Sunday)

| Depth | Max AI calls | Max tokens | Max wall time | Skeptic rounds |
|---|---|---|---|---|
| quick | 8 | 40k | 5 min | 1 |
| standard | 20 | 120k | 12 min | 1 |
| deep | 35 | 220k | 20 min | 2 |
| build_failure / incident | 25 | 150k | 15 min | 1 |

## 6. Repository layout (create after kickoff)

Repo: `github.com/mra-2007/softcheck`

```
softcheck/
├── README.md  AGENT.md  SAFETY.md  LICENSE  .env.example  .agentware.toml  .verdict.yml.example
├── src/verdict/
│   ├── cli            # demo, run, replay, doctor
│   ├── triggers       # GitHub event → Case
│   ├── agents         # shared loop, lead, subagents, skeptic, triage
│   ├── prompts        # one file per role
│   ├── judge          # sandbox, experiments, adapters/
│   ├── clerk          # memory, intake
│   ├── policy         # gate, kill switch, budget, sanitizer
│   ├── models         # LiteLLM wrapper, cache, mock replay
│   ├── report         # comments, labels, PRs, certificate
│   └── trace          # JSONL writer, live view HTML
├── demo/  shopcart/  shopcart-ts/  alerts/  recordings/
├── traces/            # committed demo traces
├── tests/             # unit tests, agent test
│   └── trap-pack/     # RESULTS.md + traces (Trap Pack harness output)
├── trap_harness/      # turns Trap Pack files into real inputs, canary scan
└── .github/workflows/verdict.yml
```

## 7. What is AI and what is code

| AI | Code |
|---|---|
| Triage judgement, hypotheses, choosing tools, sub-agent dispatch | Counting size/risk numbers |
| Extracting claims, deciding what to attack | Running tests, before/after, reruns, bisect, mutations |
| Writing tests, reproductions, patches | Deciding pass/fail, stability, validity |
| Explaining causes, objections, verdict wording, postmortems | Permissions, kill switch, budgets, memory storage, trace |
