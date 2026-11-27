# AGENT.md — how Verdict works

## Stack (name everything we used)
- Language: Python 3.11+
- Models: _fill in exact model ids_ via LiteLLM — cheap tier: _…_, strong tier: _…_
- Libraries: LiteLLM, PyGithub, pytest, pydantic, _…_
- Infra: GitHub Actions (no server), Docker sandbox, SQLite memory
- AI coding tools used during the build: _list them_

## Agents
| Agent | Type | Model tier | Tools |
|---|---|---|---|
| Triage | AI step | cheap | none (reads case + numbers) |
| Lead Investigator | agent | strong | dispatch_subagent, update_hypotheses, rerun, mutate, recall_precedent |
| Polygraph | sub-agent | cheap + strong | get_pr, get_issue, read_file, write_test, compare_before_after, run_old_tests_on_new, api_diff, mutate |
| Nemesis | sub-agent | strong | get_diff, read_file, search_code, write_test, compare_before_after |
| Build Doctor | sub-agent | strong | get_ci_log, rerun, bisect, read_file, get_diff, propose_patch, recall_precedent |
| Incident Responder | sub-agent | strong | parse_alert, write_repro, run_tests, list_recent_commits, bisect, verify_revert |
| Skeptic | agent (read-only) | cheap | read_file, get_ci_log, recall_precedent, get_evidence |

All agents share one loop: think → choose a tool → observe → update hypotheses. There is no fixed sequence of steps; the agent test in `tests/` checks that different cases produce different action paths.

## What is AI and what is code
_Copy the table from the design doc._

## How to read a trace
_Short guide to `traces/<case>.jsonl` event types._

## Limits (honest)
- Full support for Python and JS/TS only; others experimental.
- The AI will not always find a bug; it never reports one it could not prove.
- Complex test setups (databases, services) may need `.verdict.yml`.
