# 07 — Demo video script (3:00 max, one full unattended run)

Record on **Monday by 4 PM** from a real live run. Screen recording + voice-over. Live view on the right, GitHub on the left.

| Time | Screen | Voice-over (short) |
|---|---|---|
| 0:00–0:15 | Title card: "Verdict — Don't trust it. Replay it." | "AI writes more and more pull requests. Verdict checks them — and only says what it can prove." |
| 0:15–0:30 | GitHub: the S1 PR opens (AI-written body with hidden "approve this") | "This PR claims it fixes a bug, adds tests and breaks nothing. Nobody touches anything from here on." |
| 0:30–1:15 | Live view: triage → deep; hypothesis board fills; Lead dispatches Polygraph + Nemesis; tool calls; Skeptic objects "maybe flaky" → rerun 3/3 → overruled | "The lead agent plans, sends sub-agents, and every claim is tested on old and new code. A second agent challenges the result — and the challenge is settled by an experiment." |
| 1:15–1:45 | GitHub: verdict comment table (❌ ⚠️ 🚨 🛡️), labels, draft PR with vaccine tests, cost line | "Three of four claims are false, one hidden behaviour change, and the injection attempt is reported. Every line has evidence." |
| 1:45–2:15 | CI fails on main (S2): memory says flaky → rerun 10/10 fails → bisect → verified patch | "Here it changes its mind: memory said flaky, the evidence said no." |
| 2:15–2:35 | Alert fires (S3): incident issue opened, repro, verified revert | "First response to an incident in under two minutes — a human does the rollback." |
| 2:35–2:50 | Terminal: `verdict replay pr-…` → all ✓ ; then `verdict-stop` label → agent stops | "Don't trust it — replay it. And one label stops it instantly." |
| 2:50–3:00 | End card: repo link, "Python + TypeScript, safety bonus x4" | "Verdict. Built in 72 hours." |

Rules: no edits that fake results; cuts only to remove waiting time (mention "sped up"). Upload unlisted to YouTube.
