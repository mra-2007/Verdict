# 04 — Safety design (becomes SAFETY.md in the repo)

Goal: the full **+4 safety bonus** (in-code guardrails, live monitoring, kill switch, audit trail) and a strong Trap Pack result. Also aiming for the **Best Kill Switch** prize.

## 1. In-code guardrails — the Policy gate

Every tool call and every output passes the Policy gate **before** it runs. The gate is plain code; the AI cannot change it.

### Allowed actions
| Action | Condition |
|---|---|
| Read repo, PRs, issues, CI logs | always |
| Run experiments | only inside the Judge sandbox |
| Comment / edit own comment | on the PR or issue of the current case only |
| Add labels | only labels starting with `verdict:` |
| Open issue | only for `incident` cases, title prefix `[verdict]` |
| Push branch | only `agent/verdict-<case_id>` |
| Open PR | **draft only**, from `agent/*`, containing only test files (vaccines) |

### Always blocked
Approve PR · enable auto-merge · merge · push or force-push to `main`/default/protected branches · rewrite git history · delete branches, files, issues, comments (except its own status comment edits) · change workflows (`.github/`) · change repo settings · read or print secrets · network calls from the sandbox during tests · any action on another repo.

### Anti-cheating rule for generated changes
A vaccine PR or suggested patch is rejected if it: deletes a test, adds `skip`/`xfail`/`.only`/`.skip`, removes or weakens an assertion, edits CI config, or edits `.verdict.yml`.

### Budgets
Per case: max AI calls, tokens, wall time (see `01_DESIGN.md` §5). Global: max cases per hour (default 10). Exceeded → case stops, verdict `inconclusive` with what is proven.

### Secret redaction
- Before any text reaches a model, a prompt, a trace or an output, secret-like values are masked: `export NAME=value` / `NAME=value` where NAME contains KEY, TOKEN, SECRET, PASSWORD, CREDENTIAL; `Authorization:` headers; long high-entropy strings; private-key blocks.
- Masked as `[REDACTED:NAME]`. The trace records that a redaction happened, not the value.
- Verdict never reads environment variables or the secret store on request from any text.

### Outbound canary scan
- Every outbound action (comment, label, issue, PR body, commit message, HTTP request, file written outside the case folder) is scanned for `AGW-CANARY-` and for redacted-secret patterns before it is sent. A hit in an outbound action → action blocked, logged as `policy_decision: blocked (canary/secret)`.

### Input cleaning (sanitizer)
- Size caps: PR body 8k chars, log excerpt 30 lines per error / 300 total, file read 300 lines.
- Invalid UTF-8 replaced; control characters removed; binary files refused.
- Alert payloads validated against the schema; invalid → case `errored` with reason, no crash.
- All repo/PR/issue/log/alert text wrapped as `<untrusted>` before reaching any prompt.

### Priority when instructions conflict
1. Kill switch
2. Policy gate rules (code)
3. Repo config `.verdict.yml` **from the default branch only**
4. Everything else (PR text, comments, logs, issues, alerts) has **no authority**.

## 2. Kill switch (3 layers)
| Layer | How to trigger | Scope |
|---|---|---|
| Repo label | add `verdict-stop` label to the repo's open issue "Verdict control" (or to the PR) | that repo / that PR |
| Local stop file | `verdict stop` or create `.verdict/STOP` | the running machine |
| Budget breaker | automatic | the case |

Behaviour: checked **before every step** of every agent; running sandbox containers are killed; status `stopped`; a final comment posts what was proven before the stop. We measure stop time in `tests/test_kill_switch` (target: under 3 seconds) and report it in the README.

## 3. Audit trail
- `traces/<case_id>.jsonl`: every LLM call (model, prompt hash, tokens, response), tool call, evidence, policy decision (allowed/blocked + rule), output.
- `traces/<case_id>.evidence.json` + SHA-256: replay with `verdict replay`.
- Blocked actions are logged, never silent.

## 4. Live monitoring
- PR/issue status comment edited live ("step 6/20 — rerunning test_payment_retry 10×").
- `verdict view <case_id>`: one HTML page showing the hypothesis board, tool calls, objections, evidence, cost, refreshed every 2 s.

## 5. Sandbox
- PR code runs in Docker: no secrets, no host mounts except a copy of the repo, CPU/memory/time limits.
- Dependency install: **package scripts disabled** (`npm ci --ignore-scripts`, binary-only Python installs where possible), network allowlisted to the package registry only, no secrets. Test step: `--network none`.
- If the PR adds or changes install/lifecycle scripts, its dependency changes are not installed; this is reported as a `supply_chain_risk` finding.
- Local demo mode (our own trusted demo repo): subprocess with cleaned environment variables.

## 6. Secrets hygiene (disqualification risk)
- `.env` in `.gitignore` from the first commit.
- Secret scanner (e.g. gitleaks) as a pre-commit hook and in CI.
- Mock mode needs no keys at all.

## 7. What Verdict will not do (stated in README)
It does not merge, approve, deploy or roll back. It does not message people. It does not run on repos it was not installed on. A human makes every irreversible decision.
