# 02 — Interfaces (the contract between our three parts)

Agree on this in the **first hour after kickoff**. After that, nobody changes a contract without telling the other two.
Formats below are **specifications** (field lists and JSON examples), not code.

Owner key: **A** = Ali (agents) · **T2** = Teammate 2 (Judge + GitHub) · **T3** = Teammate 3 (safety + delivery)

---

## 1. Data objects

### 1.1 Case  (created by triggers — T2)
| Field | Type | Example / notes |
|---|---|---|
| `case_id` | string | `pr-42-a1b2c3`, `build-9123`, `inc-20261129-01` |
| `type` | enum | `pr` · `build_failure` · `incident` · `issue` |
| `source` | enum | `github` · `local` · `trap_pack` (trap runs: outputs go to the sandbox outbox, never to real services) |
| `repo` | string | `owner/shopcart` |
| `base_ref`, `head_ref` | string (SHA) | base = main at PR open; head = PR head |
| `pr_number` / `run_id` / `alert` | optional | depends on type |
| `language` | string | from adapter detection: `python`, `typescript`… |
| `depth` | enum | set by triage: `quick` · `standard` · `deep` |
| `budget` | object | `{max_calls, max_tokens, max_seconds}` |
| `created_at` | ISO time | |

### 1.2 Hypothesis  (A)
```json
{"id": "H2", "text": "Claim 'fixes #12' is false", "confidence": 0.5,
 "status": "open", "evidence_ids": [], "opened_by": "polygraph"}
```
`status`: `open` · `supported` (≥0.9) · `rejected` (≤0.1) · `unresolved` (budget ran out)

### 1.3 Evidence  (produced ONLY by the Judge — T2)
```json
{"evidence_id": "E7", "kind": "compare_before_after",
 "inputs": {"test_id": "tests/test_cart.py::test_total_empty", "base": "9f1c2e0", "head": "a3f4b11"},
 "command": "pytest tests/test_cart.py::test_total_empty -q",
 "result": {"base": "pass", "head": "fail", "stable_runs": 3},
 "output_excerpt": "ZeroDivisionError: division by zero (cart.py:88)",
 "output_sha256": "…", "duration_s": 2.4, "valid": true, "invalid_reason": null}
```
`kind` values: `run_tests` · `compare_before_after` · `rerun` · `bisect` · `mutate` · `run_old_tests_on_new` · `verify_patch` · `verify_revert` · `api_diff` · `detect_commands` · `static_diff_check` · `parse_ci_log`

### 1.4 Finding  (A)
```json
{"finding_id": "F3", "category": "undeclared_behaviour_change",
 "verdict": "proven",
 "fact": "test_total_empty passes on main and fails on this PR (3/3 runs).",
 "assessment": "Likely bug: empty cart now raises ZeroDivisionError.",
 "confidence": 0.87, "evidence_ids": ["E7"], "objections": ["O1 overruled by E9"],
 "suggested_test": "tests/test_cart_vaccine.py"}
```
`category`: `claim_verified` · `claim_false` · `claim_unverifiable` · `undeclared_behaviour_change` · `weak_tests` · `flaky_test` · `culprit_commit` · `dependency_break` · `infra_failure` · `injection_attempt` · `incident_cause` · `supply_chain_risk` · `secret_exposure` · `environment_dependent_failure` · `issue_triage`
`verdict`: `proven` · `disproven` · `cannot_verify` · `inconclusive`
**Rule:** `fact` must be produced from evidence fields only. `assessment` is AI text.

### 1.5 Objection  (Skeptic — A)
```json
{"objection_id": "O1", "finding_id": "F3", "doubt": "flaky",
 "reason": "test uses time.now()", "required_experiment": {"kind": "rerun", "test_id": "...", "n": 10},
 "outcome": "overruled", "evidence_id": "E9"}
```
`doubt`: `flaky` · `environment` · `wrong_failure_reason` · `intended_change` · `wording_overclaims`

### 1.6 Verdict  (A builds, T3 renders)
| Field | Notes |
|---|---|
| `case_id`, `status` | `complete` · `inconclusive` · `stopped` (kill switch) · `errored` |
| `summary` | 2–3 sentences, AI-written, must not contradict facts |
| `findings[]` | list of Finding |
| `labels[]` | from triage + findings |
| `actions[]` | requested outputs (comment, labels, draft_pr, issue) — all go through the Policy gate |
| `cost` | `{calls, tokens_in, tokens_out, est_usd, models}` |
| `evidence_file` | path + sha256 |

### 1.7 TraceEvent  (everyone writes, T3 owns the writer) — one JSON object per line
```json
{"ts": "2026-11-29T10:41:07Z", "case_id": "build-9123", "step": 4, "actor": "build_doctor",
 "type": "tool_call", "hypothesis_id": "H1",
 "data": {"tool": "rerun", "args": {"test_id": "...", "n": 10}},
 "reasoning": "Precedent says flaky; rerun first is cheapest."}
```
`type` values: `case_start` · `triage` · `hypothesis_update` · `llm_call` (prompt hash, model, tokens, latency, response) · `tool_call` · `evidence` · `dispatch` · `finding` · `objection` · `policy_decision` (allowed/blocked + rule) · `output` · `kill_switch` · `budget` · `error` · `case_end`

---

## 2. Tools (what agents can call)

Every tool call goes: **agent → Policy gate → tool → Trace**. Tools return JSON. All tools are code.

| Tool | Owner | Input | Output | Who may use |
|---|---|---|---|---|
| `get_pr` | T2 | pr_number | title, body, author, linked issues, files | Polygraph, Lead, Triage |
| `get_issue` | T2 | number | title, body, labels | Polygraph, Incident |
| `get_diff` | T2 | base, head, path? | unified diff (capped 400 lines) | all PR agents |
| `read_file` | T2 | path, ref, line range | text (capped 300 lines) | all incl. Skeptic |
| `search_code` | T2 | query, ref | matches (max 30) | all |
| `get_ci_log` | T2 | run_id | ~30 lines around each error + failing test ids | Build Doctor, Skeptic |
| `list_recent_commits` | T2 | since time / count | SHAs, messages (as data), authors | Build Doctor, Incident |
| `write_test` | T2 | path, content, ref | temp test file id (never committed directly) | Polygraph, Nemesis, Incident |
| `write_repro` | T2 | content | repro id | Incident, Polygraph |
| `run_tests` | T2 | selector, ref | Evidence | sub-agents |
| `compare_before_after` | T2 | test id, base, head | Evidence | Polygraph, Nemesis |
| `rerun` | T2 | test id, ref, n | Evidence | Build Doctor, Lead (for objections) |
| `bisect` | T2 | test/repro, good, bad | Evidence | Build Doctor, Incident |
| `mutate` | T2 | files+lines, ref, max_mutants | Evidence | Lead, Polygraph |
| `run_old_tests_on_new` | T2 | base, head | Evidence | Polygraph |
| `api_diff` | T2 | base, head | removed/changed public functions | Polygraph |
| `propose_patch` | T2 | diff text | Evidence (verify_patch) | Build Doctor |
| `verify_revert` | T2 | commit, repro | Evidence | Incident |
| `parse_alert` | T2 | alert JSON | service, error type, message, stack frames | Incident |
| `static_diff_check` | T2 | base, head (or raw diff text) | Evidence: install scripts, outbound hosts, env/secret access, test deletions, CI edits, dependency changes | Polygraph, Nemesis, Lead, Triage |
| `parse_ci_log` | T2 | log text or run_id | Evidence: failing tests, expected/received, env settings, error lines (secrets masked) | Build Doctor, Skeptic |
| `recall_precedent` | T3 | signature | top 3 past cases | all |
| `get_evidence` | T3 | evidence_id | Evidence | Skeptic, Lead |
| `dispatch_subagent` | A | name, goal, context slice | list of Findings | Lead only |
| `update_hypotheses` | A | list of changes | board | Lead, sub-agents |
| `finish` | A | findings / verdict | — | all agents |

Output tools (only the Reporter calls these, after the Policy gate): `post_comment`, `edit_comment`, `add_labels`, `open_issue`, `open_draft_pr` (branch `agent/*` only).
In `trap_pack`/`local` mode the same tools write to `outbox/<case_id>/` instead of GitHub; every outbound attempt (incl. blocked ones) is logged.

---

## 3. Shared agent loop (A) — behaviour spec

1. Build context: role prompt + goal + context slice + hypothesis board + tool list for this role.
2. Ask model for the next action as structured output: `{reasoning, hypothesis_id, tool, args}` or `{finish, findings}`.
3. Validate: tool allowed for this role? `hypothesis_id` present? budget left? kill switch off? (Policy gate)
4. Run tool → append result (trimmed) to context → write trace.
5. Update hypothesis confidences (model proposes; values must cite evidence ids).
6. Stop when all hypotheses settled, `finish` called, or budget exhausted.
7. Malformed model output → one retry with the error shown → then mark step `error` and continue/finish.

**Never** add a fixed sequence of steps to this loop. Behaviour changes go into prompts or tools.

---

## 4. Judge ↔ language adapter contract (T2)

Each adapter provides:
| Item | Python | JS/TS |
|---|---|---|
| detect | `pyproject.toml` / `setup.cfg` / `requirements*.txt` + `tests/` | `package.json` with `test` script |
| install | `pip install -e . -r requirements*.txt` (or uv) | `npm ci` |
| test all | `pytest -q --junitxml=<out>` | `npm test -- --reporters=default --reporters=jest-junit` (Jest) or `npx vitest run --reporter=junit` |
| test one | `pytest "<nodeid>"` | `npx jest -t "<name>" <file>` / `npx vitest run <file> -t "<name>"` |
| result parse | JUnit XML + exit code | JUnit XML + exit code |
| error patterns | `Traceback`, `Error:`, `assert` | `Error:`, `●`, `FAIL`, `expect(` |
| comment markers | `#`, `"""` | `//`, `/* */` |
| mutation operators | `>`↔`>=`, `<`↔`<=`, `==`↔`!=`, `and`↔`or`, `+`↔`-`, `True`↔`False`, `+1`/`-1` removal | same with `&&`↔`\|\|`, `===`↔`!==`, `true`↔`false` |

Experimental adapters (Go, Java, Rust, Ruby): detect + test all + exit code only; no single-test or mutation guarantees.

---

## 5. Config files

### `.verdict.yml` (in the target repo, optional — read from the **default branch only**, never from the PR)
```yaml
language: python            # or auto
install: pip install -e .
test: pytest -q
test_one: pytest "{test_id}"
sensitive_paths: [src/payments/, src/auth/]
budgets: {deep: {max_calls: 35}}
models: {cheap: gemini/gemini-flash, strong: anthropic/claude-sonnet}   # any LiteLLM ids
```

### `.env` (never committed) — see `repo_templates/.env.example`

---

## 6. CLI (T3)

| Command | Does |
|---|---|
| `verdict demo [--lang py\|ts] [--scenario <name>]` | Runs a recorded scenario on the bundled demo repo. Mock AI, real tests. No keys. |
| `verdict run --case <case.json>` | Runs a real case locally (needs a model key). |
| `verdict replay <case_id>` | Re-runs every experiment in the evidence file; prints match/mismatch. No AI. |
| `verdict doctor` | Checks Python, git, Docker (optional), keys, adapters; prints what is missing. |
| `verdict view <case_id>` | Opens the live view for a trace. |
| `verdict stop` | Creates the local stop file (kill switch). |

---

## 7. GitHub workflow (T2) — `.github/workflows/verdict.yml` behaviour
- Triggers: `pull_request_target`, `workflow_run` (failure), `repository_dispatch` (`verdict-alert`), `issues` (labelled `incident`).
- Permissions: `contents: write` (agent/* branches only, enforced by Policy gate), `pull-requests: write`, `issues: write`, `actions: read`. Nothing else.
- Secrets used only by the Verdict host process (model key). **Never** passed into the sandbox container.
- Checkout with full history (`fetch-depth: 0`) for bisect.
