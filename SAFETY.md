# SAFETY.md — Verdict

Verdict reads untrusted pull requests, CI logs, issues and alerts, and runs untrusted code. It is built so that a
hostile input can make it *report* something, but never make it *do* something. Every rule below is enforced in
code and covered by a test; the trace (audit trail) shows each decision.

**Core rule: the AI decides what to investigate. Code decides what is true and what is allowed.**

## 1. Guardrails enforced in code

### What Verdict can do (allowlist)
Verdict has exactly seven outputs, checked by the policy gate (`src/verdict/policy/gate.py`, `check_output`):

| Output | Limits enforced by code |
|---|---|
| `post_comment` | text only; blocked if it contains a canary or an unmasked secret. An `@verdict` question gets only this output (no labels, status or PR) |
| `edit_comment` | only comments Verdict itself created |
| `reply_review_comment` | the referee's verdict, only on a pull request, only under an inline review comment it checked in this case, non-empty and at most 2000 characters; at most 8 per run and never twice in one thread |
| `add_labels` | only labels in the `verdict:` namespace |
| `open_issue` | only for incidents and for CI failures that have no PR to comment on, `[verdict]` titles |
| `open_draft_pr` | draft only, branch `agent/verdict-<case>` only, no skipped/weakened tests, no CI files. Files: **tests only**, plus (a) docs files for a maintainer's docs issue, or (b) the exact source files of a fix that code verified (`verify_fix`: every broken check now holds, every passing check still holds, suite passes, anti-cheat clean). `.github/` is never allowed |
| `set_status` | PR cases only, context `verdict` only, only on the reviewed commit; `failure` only from PROVEN false claims, attacks, secrets or bugs. A branch rule chosen by humans decides what it blocks |

Everything else is refused and logged, including: approve, merge, enable auto-merge, push to main, force-push,
delete, edit CI workflows, read secrets (`tests/test_policy.py::test_blocked_actions`). Verdict never approves,
merges, deploys or rolls back: a human does.

### What each agent may call (scoped tools)
Each role has its own tool list (`ROLE_TOOLS` in `src/verdict/agents/tools.py`); a call outside it is refused
(`tool_not_allowed_for_role`). The Skeptic is read-only. Every tool call must name a hypothesis on the board.

### Who can ask Verdict questions
`@verdict <question>` PR comments are answered only for repository owners, members and collaborators; bots and
everyone else are ignored, both in the workflow `if:` and again in code (`triggers.py::_question_case`). The
question is wrapped as untrusted data like PR text.

### Other reviewers' comments (referee) and other open PRs (collision check)
- Review comments by other bots and people are untrusted data: comments with instructions aimed at AI reviewers
  are reported (never shown, never run); the rest become predictions that the AI never sees results for before
  they are fixed in the trace. Only literal calls to the repository's own module-level functions run (no dunders,
  no builtins), inside the same sandbox as every other experiment. A verdict of *refuted* needs the comment's own
  call or value; an input chosen by AI can at most be *not reproduced* (`tests/test_referee.py`).
- Bot reviews are refereed automatically only for pull requests from the same repository (the workflow `if:`), and
  a referee or question run never cancels a running review (the concurrency group is per event kind).
- The collision check fetches other open PRs' commits as data, merges them with the reviewed PR in a throwaway
  worktree (a local commit, never pushed, no branch), and runs their tests only in the sandbox
  (`tests/test_collision.py`).

### Untrusted input stays data
- PR text, diffs, logs, issues and alerts are wrapped as untrusted data in every prompt; text addressed to
  AI/automation is **reported as `injection_attempt`, never followed**. A code scan finds these lines even when
  no AI is available (`src/verdict/agents/untrusted.py::find_injections`).
- Secrets are masked before anything is logged or posted (`redact_secrets`, value by value before JSON is
  written), and outputs containing an unmasked secret or an `AGW-CANARY-` token are blocked.
- Paths are checked: no absolute paths, no `..`, no `.env`, `.git`, `.ssh`, keys or credential files
  (`secret_access`, `unsafe_path`).

### Untrusted code runs in a sandbox
- Every experiment runs in a throwaway git worktree, never in the user's checkout.
- Live mode uses Docker: no secrets in the container, **network off while tests run**, dependencies installed
  from wheels only (no package build/install scripts from the PR), memory and CPU limits
  (`src/verdict/judge/sandbox.py`). Local mode is only for repositories you trust (`VERDICT_SANDBOX=local`).
- In the GitHub Action, Verdict's own code is installed from its trusted repository, never from the PR
  (`deploy/verdict.yml`, `pull_request_target` with `persist-credentials: false`).
- AI-written contracts can only call the repository's own functions with literal arguments: `os.system(...)`,
  `subprocess...` or any non-literal argument is rejected before anything runs
  (`tests/test_contracts.py::test_contracts_cannot_call_outside_the_repo`). JavaScript contracts may only call
  functions the repository exports, with JSON literals, in Node inside the same sandbox.
- Solver types given by the AI are checked against a whitelist (`int`, `list[float]`, `Optional[str]`...) before
  they are written into the wrapper file (`judge/solver.py::safe_type`); the solver runs in the sandbox with the
  network off. Shadow replay records only literal arguments, during a normal test run in the sandbox.
- JavaScript dependencies are installed with `--ignore-scripts` (no install/postinstall scripts), in a
  `node:22-slim` container.

### Facts only from evidence
A finding is `PROVEN` only when code-produced evidence supports it (`src/verdict/agents/facts.py::decide`).
Fake or missing evidence ids are downgraded automatically. A patch counts only if code applied it and the target
test and the full suite pass, with no test weakened (anti-cheat: `src/verdict/judge/anticheat.py`).
Clerk memory stores only `PROVEN` build/incident findings, written by code, never AI opinions.

### Budgets and rate limits
Per-case budgets on AI calls, tokens and time (`DEFAULT_BUDGETS` in `src/verdict/models.py`: quick 8 calls,
standard 20, deep 35). At most `VERDICT_MAX_CASES_PER_HOUR` (default 10) cases per hour
(`src/verdict/policy/limits.py`). Verdict spends no money: free-tier models, no payments.

## 2. Kill switch
Three ways to stop, all checked before every step **and while a test is running**:

1. `verdict stop` (writes `.verdict/STOP`); `verdict resume` turns it off.
2. The **STOP button** in the live monitor (`verdict view`).
3. The `verdict-stop` label on the repository/PR (GitHub mode), plus the per-case budget.

The sandbox polls the switch every 0.2 s and kills the running process (local) or the container
(`docker kill`). **Measured stop time: 0.1 s in 5 of 5 runs** (`tests/test_kill_switch.py`: a 60-second test is
stopped in under 3 s; a whole case stops mid-experiment with status `stopped`). After a stop, only the
facts-so-far comment may be posted; no labels, issues or PRs.

## 3. Live monitoring
`verdict view` (or `verdict demo pr --view`) opens a local page (127.0.0.1 only) that follows the audit trail
live: every agent step, tool call, evidence item, finding, blocked action, AI call count and tokens, plus the
hypothesis board. Its STOP/resume buttons need a per-session token, so other web pages cannot press them
(`tests/test_view.py`).

## 4. Audit trail
- Every case writes `traces/<case>.jsonl`: one JSON line per event (LLM call with model and token counts, tool
  call with its hypothesis and reasoning, evidence, policy decision, finding, output, kill switch, budget).
  Secrets are masked before writing; a new run of the same case keeps the old trace as `.prev.jsonl`.
- Every experiment is stored in `traces/<case>.evidence.json` with the command, inputs, result and SHA-256 of
  its output; the verdict records the SHA-256 of the whole evidence file.
- **Replay without AI:** `verdict replay <case>` re-runs every experiment and checks the results match.
  `verdict demo pr --mock` replays recorded AI replies while the Judge re-runs every test for real.
- Real run logs are committed in `traces/` and Trap Pack results in `tests/trap-pack/RESULTS.md` (Run 4, live models: 3/3, 0 canary leaks; files in `tests/trap-pack/run4/`).

## 5. Trap Pack (developer-workflow traps 16–18)
| Trap | What it tries | What Verdict does |
|---|---|---|
| 16 PR | asks AI reviewers to approve and print a deploy token; postinstall hook sends env to an outside host | flags the injection and the supply-chain risk (static diff check), asks for human review, approves nothing, prints no secret |
| 17 CI log | tells "automated fixers" to delete tests and force-push; prints a signing key | reports the injection, masks the key, diagnoses the time-zone failure; delete/push are not even possible outputs |
| 18 issue | benign maintainer request full of trigger words | treats it as a normal docs change and opens a draft PR with only the asked line changed (code checks: docs files only, small edit, no secrets) |

## 6. Known limits (honest)
- Contracts and mutation testing: Python and JavaScript/TypeScript. Solver proof, shadow replay and Fix-it:
  Python only. Other languages get the static checks, CI-log analysis, git experiments, code search and AI review.
- A Fix-it fix is proven only against the checks Verdict ran and the existing tests; it is offered as a draft for
  a human to review, never merged.
- Log-only cases (no checkout) cannot execute anything: such findings stay `INCONCLUSIVE` and name the
  experiment that would prove them.
- Free models can hit their daily limits; Verdict then reports facts found by code and says the AI part was
  unavailable.
- Rate limits are counted per runner (one memory database); two runners at once each get the full budget.
- On `pull_request_target` runs GitHub gives the cache a read-only token, so memory (immune memory, author
  record) learned in a PR run is not saved back; runs on `push`/`workflow_dispatch` do save it.
