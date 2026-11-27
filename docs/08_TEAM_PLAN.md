# 08 — Team plan

## 1. Roles
| Person | Owns | Delivers |
|---|---|---|
| **Ali — AI brain** | `agents/`, `prompts/`, triage | Shared agent loop, Lead Investigator, 4 sub-agents, Skeptic, issue triage, Build Doctor log-only mode, hypothesis board, verdict assembly, prompt tuning, the agent test |
| **Teammate 2 — Judge + GitHub** | `judge/`, `triggers/`, workflow | Sandbox runner (install scripts disabled, registry-only network), all experiments incl. `static_diff_check` and `parse_ci_log`, Python + JS/TS adapters, auto-detect, GitHub tools (`get_pr`, logs…), GitHub Action, output tools |
| **Teammate 3 — safety + delivery** | `policy/`, `trace/`, `clerk/`, `report/`, `models/`, `cli/`, `trap_harness/`, demo repos | Policy gate, kill switch, sanitizer + secret redaction, canary scan, Trap Pack harness, trace + live view, memory + intake, model layer + mock replay, reporter, replay, `shopcart` + `shopcart-ts`, Trap Pack runs, README/AGENT/SAFETY, video |

If one part is ahead, that person takes the next item from the cut list or helps testing — do not start new features.

## 2. Timeline (India time)

| When | Ali | Teammate 2 | Teammate 3 | Milestone |
|---|---|---|---|---|
| **Fri 11:30 PM – 12:30 AM** | All: repo skeleton, agree `02_INTERFACES.md`, stubs for every tool returning fake data, `.gitignore` + secret scan | | | Everyone can work in parallel |
| Sat 12:30 – 4 AM | Agent loop + Lead with stub tools | Python adapter, `run_tests`, `rerun`, `compare_before_after` | Policy gate, trace writer, model layer | — |
| Sat morning (sleep in shifts) | Build Doctor prompt + loop | `bisect`, `get_ci_log`, `verify_patch` | `shopcart` repo + history + S2 | — |
| **Sat evening** | Integrate | Integrate | Integrate | ✅ **S2 (build failure) end to end, live model** |
| Sat night | Read Trap Pack with all | GitHub Action trigger for CI failure | Trap Pack mapping | — |
| **Sun day** | Polygraph, Nemesis, Skeptic | `mutate`, `api_diff`, `run_old_tests_on_new`, PR tools, JS/TS adapter | Reporter (comment/labels/draft PR), Clerk + intake, replay | ✅ **S1 (PR) end to end** |
| Sun night | Prompt tuning on S1/S2 | `shopcart-ts` + TS scenarios | Trap Pack full run + `tests/trap_pack/` | — |
| **Mon until 1 PM** | Incident Responder, triage depth | `repository_dispatch`, `verify_revert`, auto-detect | Live view, mock mode recordings, kill-switch test | ✅ **S3 (incident) end to end** |
| Mon 1 – 4 PM | Agent test, fixes | Fixes, Docker sandbox in Action | Record demo video | ✅ **Video recorded** |
| Mon 4 – 8 PM | README review | Fresh-clone setup test | README, AGENT.md, SAFETY.md, make repo public, submit | ✅ **Submitted by 8 PM** |
| Mon 8 – 11:30 PM | Only small fixes, resubmit if better | | | Code freeze 11:30 PM |

## 3. Cut order if behind (cut from the top)
1. Follow-through (re-checks after new commits, incident auto-close)
2. CI-history intake for memory (keep manual precedents)
3. `shopcart-ts` reduced to one scenario
4. Skeptic second round
**Never cut:** the five jobs' core, Policy gate, kill switch, trace, replay, mock mode, README.

## 4. Git workflow
- `main` protected by habit: small PRs or direct small commits, **commit at least every hour**.
- Commit messages: `area: what` (e.g. `judge: add rerun experiment`).
- Never commit `.env`, keys, or recordings containing keys (recordings store responses only).
- Tag working milestones: `m1-build-failure`, `m2-pr`, `m3-incident`, `submit-1`.

## 5. Definition of done (for any part)
Runs end to end on the demo repo · writes trace events · respects budgets and kill switch · has at least one test · no secrets in code.

## 6. Communication
- Shared chat channel for blockers; post every milestone with a trace link.
- Changing an interface? Post first, wait for 👍 from the other two.
- Sleep in shifts so someone is always building Sat/Sun.
