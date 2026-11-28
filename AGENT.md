# AGENT.md — how Verdict works

**The AI decides what to investigate. The code decides what is true.**

## Stack
- Python 3.11+, pydantic, LiteLLM (any provider), PyGithub, pytest, SQLite (Clerk memory), Docker (live sandbox),
  GitHub Actions (no server).
- Models (free tiers, all via LiteLLM, configured in `.env`):
  - strong tier (investigating agents): `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b`, then
    `groq/openai/gpt-oss-120b`
  - cheap tier (triage, Skeptic): `nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b`, then
    `gemini/gemini-3.5-flash-lite`
  - fallback: `openrouter/nvidia/nemotron-3-ultra-550b-a55b:free`, `openrouter/google/gemma-4-31b-it:free`,
    `gemini/gemini-3.6-flash`, `gemini/gemini-3.5-flash`
  - council extras (one model per family, free on the NVIDIA key): `nvidia_nim/qwen/qwen3-coder-480b-a35b-instruct`,
    `nvidia_nim/moonshotai/kimi-k2-instruct`, `nvidia_nim/deepseek-ai/deepseek-v3.1-terminus` (+ strong tier)
  - coder tier (writes fixes and docs edits): Qwen3-Coder, then the strong tier
  - code embeddings (navigator, optional): `nvidia_nim/nvidia/nv-embedcode-7b-v1`; BM25 alone when absent
  - local, nothing leaves the machine: `ollama_chat/<model>` needs no key
  - The strong tier never falls back to a cheap model. Rate limits are waited out, daily quotas skip the model, a
    wrong or retired model id is skipped (`verdict doctor --ping` calls each configured model once).
- AI coding tools used to build it: Claude.

## Architecture

```
trigger (GitHub Action / CLI: PR opened, CI failed, incident issue, alert)
  -> case (PR, build failure, incident, issue)
  -> baseline checks by code (no AI): static diff scan, API diff, old tests on new code, mutation testing,
     solver search of fully typed changed functions, CI-log parsing, injection scan
  -> triage (AI): depth quick / standard / deep -> budget (calls, tokens, time)
  -> Lead Investigator (agent) -- dispatches --> Polygraph | Nemesis (+ attack council) | Build Doctor |
                                                Incident Responder          (all real agent loops)
  -> Judge (plain code): every experiment in a throwaway git worktree / Docker sandbox -> Evidence
  -> findings built by code from Evidence (facts.decide): PROVEN / INCONCLUSIVE / CANNOT_VERIFY
  -> shadow replay by code: real calls from the base test suite replayed on head
  -> Skeptic (agent, read-only) objects; objections are settled by experiments, not by argument
  -> Fix-it: coder model writes a fix for a proven bug; code re-runs every check on it
  -> policy gate -> one comment + verdict: labels (+ draft PR of verified tests / verified fix, incident issue)
  (PR comment "@verdict <question>" by a maintainer -> Answerer agent -> one reply, nothing else)
  -> audit trail: traces/<case>.jsonl + <case>.evidence.json (SHA-256), replayable without AI
```

## Agents

| Agent | Kind | Tier | What it decides | Tools |
|---|---|---|---|---|
| Triage | AI step | cheap | depth/budget of a PR, issue type | none |
| Lead Investigator | agent | strong | hypotheses, which sub-agent to send, when the case is done | dispatch_subagent, check_contracts, write_test, compare_before_after, rerun, mutate, check_vaccine, api_diff, run_old_tests_on_new, static_diff_check, get_diff, read_file, recall_precedent, get_evidence |
| Polygraph | sub-agent | strong | which PR claims to check and how; turns claims into contracts | get_pr, get_issue, get_diff, read_file, search_code, static_diff_check, check_contracts, write_test, compare_before_after, run_old_tests_on_new, api_diff, mutate, check_vaccine |
| Attack council | several models, one call each | different providers | edge-case calls of the changed functions (diversity: a wrong idea costs nothing, code checks it) | proposes contracts only |
| Nemesis | sub-agent | strong | how to break the change; which changes were undeclared; vaccine tests | get_pr, get_diff, read_file, search_code, check_contracts, write_test, compare_before_after, check_vaccine |
| Build Doctor | sub-agent | strong | flaky or real, culprit commit, the fix | get_ci_log, parse_ci_log, check_contracts, write_test, run_tests, rerun, bisect, read_file, get_diff, list_recent_commits, propose_patch, recall_precedent |
| Incident Responder | sub-agent | strong | reproduction, culprit, whether a revert fixes it | get_alert, check_contracts, write_test, run_tests, list_recent_commits, bisect, verify_revert, read_file, search_code, recall_precedent |
| Skeptic | agent, read-only | cheap | objections to draft findings | read_file, find_code, get_ci_log, recall_precedent, get_evidence |
| Fix-it | AI step + code loop | coder | the code change that fixes a proven bug (max 2 tries, the second with the failing facts) | edits only; `verify_fix` runs every check |
| Answerer | agent | strong | how to answer a maintainer's `@verdict` question with experiments | get_diff, read_file, find_code, who_calls, related_tests, impact, check_contracts, solver_check, write_test, compare_before_after, run_tests |

Lead, Polygraph, Nemesis also have `solver_check` (SMT search of all inputs) and every investigating agent has
`find_code` (repository search). The attack council now takes one model per *family* (Qwen, Kimi, DeepSeek,
Nemotron, gpt-oss), up to 4 answers.

All agents share one loop (`src/verdict/agents/loop.py`): think -> choose a tool for a named hypothesis ->
observe -> update the hypothesis board. There is no fixed sequence of steps; the order comes from the model.
Code reviews a sub-agent's finish once or twice (e.g. "you have a checkout: run bisect before finishing",
"your probe asserts the bug instead of the fix") and the agent decides what to do next.

## What is AI and what is code

| AI | Code |
|---|---|
| reading PR text, issues, logs, alerts | parsing logs, diffs, APIs (AST), test reports |
| choosing hypotheses, sub-agents and experiments | running every experiment (tests, contracts, mutation, bisect, patches, reverts) |
| writing contracts, reproduction tests, fixes | validating them (literals only, repository functions only, anti-cheat) |
| giving parameter types for the solver | the SMT search of all inputs, then running what it found |
| writing the Fix-it change | applying it, re-running every broken and passing check and the suite |
| answering a maintainer's question | the experiments behind the answer and which facts are proven |
| interpreting results, declared vs undeclared | deciding PROVEN / INCONCLUSIVE from evidence (`facts.decide`) |
| objections (Skeptic) | settling objections with an experiment |
| the summary sentence | labels, outputs and every safety rule (`policy/gate.py`) |

Safety nets, all labelled in the output: baseline checks run before the agents; if an agent proved something but
the model died before it reported it, code reports it from the evidence (`salvage`); if no agent ran a kind of
contract, a small code-written fallback runs (`fallback (code, no AI)`). With a working model these add nothing.

## Contracts (the key idea)
A contract is a one-line call plus an expectation: `{"call": "average([])", "expect": "no_error"}`
(`raises:Name`, `equals:<value>`, `same_as_base`). The AI writes them from the PR's promises and its attack
ideas; code parses them (literals only), runs them on base and head in the sandbox and records the result. A
promise that breaks on head proves a claim false; a call that returns something different on head proves a
behaviour change. Weak free models write one-line contracts far more reliably than whole test files.

## From proof to protection (code, no AI calls)
- **Property fuzzing:** a contract can describe input *shapes* instead of values, e.g.
  `total(lists(floats(0, 100, decimals=3), max_size=4))`. Code tries 200 seeded inputs on base and head and shrinks
  the first difference to the smallest example (`total([1.375])`: 1.38 before, 1.37 after).
- **Check it yourself:** every proven contract finding carries a one-line command anyone can run without Verdict.
- **Regression tests:** proven contracts become pytest tests; code runs them on base and head and keeps only those
  that behave as expected (regression test: pass -> fail; bug test: fail -> fail). They go to the draft PR.
- **Immune memory:** promises, fixes and reproduction tests that were *proven* are stored per project (keyed by its
  first commit) and re-run on every later case before any AI step. A returning bug is caught with zero AI calls
  (`verdict demo incident --mock` then `verdict demo regress --no-ai`). Pinned behaviour changes are never stored.
- **Honesty ledger:** per project and author (human or AI coding agent), code records how many claims were proven
  false or true, injection attempts and returning bugs. A poor record raises risk/depth of the next review, adds
  `verdict:author-poor-track-record` and is shown in the comment.
- **Merge gate:** a `verdict` commit status (`failure` only from proven false claims, attacks, secrets or bugs) that
  teams can make required; Verdict itself never merges.

## Deeper proofs (code, no AI calls)
- **Solver proof (`judge/solver.py`):** CrossHair turns a changed function's base and head versions into
  symbolic programs and asks Z3 for an input where they differ (types from annotations or from the AI, checked
  against a whitelist). NaN/inf are skipped, the input is simplified to readable numbers, then run for real:
  on the demo PR it found `total([-0.001])` (base -0.0, head -0.01) in about 9 s.
- **Shadow replay (`judge/shadow.py`):** a 60-line pytest plugin records the literal arguments of every call the
  base test suite makes into the changed functions; code replays them on base and head as `same_as_base`
  contracts and learns rules base always followed (never raises, never negative, at most 2 decimals, same type)
  to say which one a change breaks. It also reports changed functions that no existing test calls.
- **Verdict Bench (`bench.py`):** PRs generated from a small shop with tests: planted bugs (operator, boundary,
  constant, removed guard) kept only if hidden oracle inputs prove a real change, honest refactors kept only if
  they change nothing, all claiming "No behaviour change". Code only: 14/16 caught, 0/10 false alarms.

## Code graph and machine learning (hints for the agents, never facts)
All written from scratch in Python (no scikit-learn, nothing extra to install); every hint is labelled in the trace.

| Part | Algorithm | Used for | Quality (measured) |
|---|---|---|---|
| Code graph (`judge/codegraph.py`) | AST call graph; BFS over callers; PageRank | blast radius of a change, callers to attack, tests that reach it; GraphRAG-style context so agents on big repos read the right code | exact for static calls; dynamic calls are not seen |
| Test selection (`runner._set_test_scope`) | code graph: tests that reach the changed functions | on repositories with 40+ test files, experiments run only the affected test files instead of the whole suite; every result names its scope | Django-sized repo: graph in 6.5 s (2,786 files, 28,880 functions) |
| CI-log classifier (`ml/tree.py`) | CART decision tree (gini) on 11 yes/no log features | first guess for Build Doctor: flaky / real bug / dependency / infra / environment, shown with its rule path | 84% leave-one-out on 37 hand-labelled logs |
| PR risk (`ml/logreg.py`) | logistic regression (gradient descent, L2) on code-measured diff metrics | risk hint for triage, with the factors that raised it; can raise risk, never lower it | 90% leave-one-out on 31 labelled PRs |
| Clerk memory recall (`ml/knn.py`) | k-nearest neighbours, TF-IDF vectors, cosine similarity | finds the most similar past *proven* failure even when worded differently | — |
| Navigator (`judge/navigator.py`) | symbol index (AST for Python, declaration patterns for 8 more languages), BM25 with identifier splitting, PageRank and changed-file boosts, optional embedding re-rank | `find_code` and the repo map on big repositories | 3,300 files / 60k symbols indexed in 12 s, search in ms, cached per commit |

The training sets are small and hand-labelled (`ml/data.py`, none copied from the Trap Pack): the models point the
agents at a likely cause; only experiments decide what is true.

## How to read a trace
`traces/<case>.jsonl`, one event per line: `case_start`, `triage`, `hypothesis_update`, `llm_call` (model,
tokens), `dispatch`, `tool_call` (tool, hypothesis, reasoning), `evidence` (kind, valid, result), `finding`,
`objection`, `policy_decision` (blocked actions, finish reviews), `output`, `kill_switch`, `budget`, `error`,
`case_end`. `verdict view <case>` shows the same trail as a live page.

## Limits (honest)
- Contracts, fuzzing and mutation testing: Python and JavaScript/TypeScript. Solver proof, shadow replay and
  Fix-it: Python only. Other languages get static checks, log analysis, git experiments, code search and AI review.
- The solver needs simple parameter types and can miss differences that take longer than its time limit; what it
  does not find is not reported as safe.
- The AI will not always find a bug; Verdict never reports one it could not prove as PROVEN.
- Free-tier daily limits can stop the AI part of a run; the code-proven facts are still reported.
