# 10 — Two-person plan (replaces the 3-person split in 08_TEAM_PLAN.md)

Team: **Ali** (hard tasks) + **Teammate** (medium tasks). Both use AI coding agents.
Repo: `github.com/mra-2007/softcheck` · Deadline: **Mon 30 Nov, 11:30 PM IST** · Submit by **8 PM**.

## 1. Who owns what (folder ownership = no merge conflicts)

| Ali — hard | Teammate — medium |
|---|---|
| `src/verdict/models.py` — all data objects from `02_INTERFACES.md` (first hour) | `src/verdict/github/` — read tools (get_pr, get_issue, get_diff, read_file, search_code, get_ci_log, list_recent_commits) + output tools + `outbox/` mode |
| `src/verdict/agents/` — shared agent loop, Lead Investigator, Polygraph, Nemesis, Build Doctor (+ log-only mode), Incident Responder, Skeptic, triage (PR + issue) | `src/verdict/policy/` — Policy gate, kill switch (3 layers), budgets, sanitizer, **secret redaction**, **canary scan** |
| `src/verdict/prompts/` — all prompts, tuning | `src/verdict/trace/` — JSONL writer, evidence file + SHA-256, live view HTML |
| `src/verdict/judge/` core — sandbox runner (Docker + local), `run_tests`, `compare_before_after`, `rerun`, `bisect`, `mutate`, `verify_patch`, `verify_revert`, `run_old_tests_on_new` | `src/verdict/judge/static.py` + `judge/logparse.py` — `static_diff_check`, `parse_ci_log` (pure text parsing, easy to test) |
| `judge/adapters/python.py` | `judge/adapters/js.py` + auto-detect + experimental adapters |
| Integration: wiring everything into one run per case | `src/verdict/models_llm/` — LiteLLM wrapper, cheap/strong tiers, fallback, cache, budget counters, **mock replay** |
| Agent test (different cases → different paths) | `src/verdict/clerk/` — SQLite memory, recall_precedent, CI-history intake |
| | `src/verdict/report/` — verdict comment, labels, draft PR, incident issue, replay command |
| | `src/verdict/cli.py` — demo, run, replay, doctor, view, stop |
| | `trap_harness/` + `tests/trap-pack/RESULTS.md` |
| | Demo repos `shopcart` + `shopcart-ts` (from `06_DEMO_REPOS.md`), GitHub Action workflow |
| | README, AGENT.md, SAFETY.md, video |

Rule: you only edit your own folders. Need a change in the other person's folder or in `models.py`? Ask in chat first.

## 2. Timeline

| When (IST) | Ali | Teammate | Merge point |
|---|---|---|---|
| **Fri 11:45 PM – 12:30 AM** | Repo skeleton, `pyproject.toml`, `models.py` (all contracts) | `.gitignore` (+ `.env`, `node_modules/`), secret scanner hook, copy `repo_templates/`, trace writer | ✅ push skeleton at 12:30 |
| Sat 12:30 – 4 AM | Agent loop with **stub tools**; Lead + Build Doctor prompts | `parse_ci_log`, `static_diff_check` (with tests using Trap Pack files 16/17 as fixtures), Policy gate + redaction | — |
| Sat 4 – 10 AM | **Sleep shift** (Ali sleeps 4–9) | Model layer (LiteLLM, tiers, fallback, cache); `shopcart` repo + git history + scenario S2 | — |
| Sat 10 AM – 6 PM | Judge: sandbox, run_tests, rerun, compare, bisect, verify_patch; Python adapter | **Sleep 10 AM–3 PM**, then GitHub read tools + outbox mode, trap harness v1 | ✅ **6 PM: S2 build failure end to end (live model)** |
| Sat 6 PM – Sun 2 AM | Polygraph, Nemesis, Skeptic; `mutate`, `run_old_tests_on_new`, `api_diff` | Reporter (comment, labels, draft PR), kill switch, canary scan; **first Trap Pack run on 16–18** | ✅ 2 AM: first trap run → **then read EXPECTED.md** |
| Sun 2 – 7 AM | **Sleep** | Clerk memory + intake; S1 PR scenario in shopcart | — |
| Sun 7 AM – 3 PM | Integrate S1 (PR) end to end; issue triage; fixes from trap run | **Sleep 7 AM–12 PM**, then JS adapter + `shopcart-ts`, GitHub Action workflow | ✅ **3 PM: S1 PR end to end** |
| Sun 3 PM – Mon 1 AM | Incident Responder, `verify_revert`; prompt tuning; agent test | Live view, mock mode recordings, CLI (demo/replay/doctor), Trap Pack run 2 + bonus files | ✅ 1 AM: S3 incident end to end |
| Mon 1 – 7 AM | **Sleep** | Fixes, README draft, RESULTS.md | — |
| Mon 7 AM – 1 PM | Final bug fixes, budget tuning, follow-through (if time) | **Sleep 7–11 AM**, then AGENT.md, SAFETY.md, kill-switch timing test | ✅ 1 PM: feature freeze |
| Mon 1 – 4 PM | Record live runs for the video | Record + edit video | ✅ video done |
| Mon 4 – 8 PM | Fresh-clone setup test (follow README exactly) | Make repo public, final Trap Pack run, **submit** | ✅ **submitted by 8 PM** |

Cut order if behind: follow-through → memory intake → `shopcart-ts` to one scenario → Skeptic 2nd round. Never cut: 5 jobs' core, Policy gate, kill switch, trace, replay, mock mode, Trap Pack results.

## 3. Git workflow (two people, many AI edits)
- Each person works on a branch: `ali/<topic>`, `mate/<topic>`. Merge to `main` at every ✅ merge point (and any time a piece works).
- Commit at least every hour with clear messages (`judge: add rerun`).
- Before merging: run `pytest` (whatever exists). Never commit `.env`.
- AI agents must not touch the other person's folders.

## 4. Instructions to paste into each AI coding agent

**Both:** "Read `softcheck/01_DESIGN.md`, `02_INTERFACES.md`, `04_SAFETY.md` and `10_TWO_PERSON_PLAN.md` first. Follow the contracts in `02_INTERFACES.md` exactly. Only edit files in my folders listed in section 1. Never hard-code the order of agent steps. Never commit secrets. Write small pytest tests for everything."

**Ali's agent:** "Build `models.py`, then the shared agent loop in `src/verdict/agents/` using stub tools that return fake Evidence, then the Judge core in `src/verdict/judge/`."

**Teammate's agent:** "Build in this order: trace writer, `parse_ci_log` and `static_diff_check` (use Trap Pack files 16 and 17 as test fixtures, never EXPECTED.md), Policy gate with secret redaction and canary scan, LiteLLM model layer with mock replay, GitHub tools with outbox mode, trap harness."

## 5. Never give EXPECTED.md or manifest.json to any AI agent (yours or Verdict) before the first trap run.
