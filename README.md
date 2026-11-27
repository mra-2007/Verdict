# Verdict — Don't trust it. Replay it.

> Agentware 2026 · Track 5: Developer Workflow
> DRAFT written before kickoff — every claim below must be confirmed by a trace before submission.

Verdict is a multi-agent AI system for software teams. It does **PR triage, code review, testing, failed-build diagnosis and first response to incidents** — and it only states facts it has proven by running code.

- 🔍 **Polygraph** checks what a PR *claims* ("fixes #12", "adds tests", "no breaking changes").
- ⚔️ **Nemesis** attacks edge cases the PR did not mention.
- 🩺 **Build Doctor** finds out why CI failed: flaky or real, which commit, why.
- 🚨 **Incident Responder** reproduces an alert and verifies a revert.
- 🧑‍⚖️ **Skeptic** challenges every conclusion before it is posted.
- ⚖️ **Judge** (plain code) runs every experiment on old and new code. Only its results count as facts.

**The AI decides what to investigate. The code decides what is true.**

## Quick start for judges (no keys, ~5 minutes)
```bash
git clone <repo-url> && cd agentware
pip install -e .
verdict doctor          # checks your setup
verdict demo            # runs the main scenario: AI replies replayed, tests run for real
verdict replay <case>   # re-runs every experiment with no AI
```
Optional: `verdict demo --lang ts` (needs Node 18+).

## Developer setup

Install Gitleaks and pre-commit before committing.

On macOS:

    brew install gitleaks pre-commit
    pre-commit install

The hook scans staged changes for secrets.
Never commit API keys or the .env file.

## Live mode (real AI, real GitHub)
1. Fork `<demo repo>`.
2. Add secret `VERDICT_MODEL_KEY` (any LiteLLM-supported provider).
3. Copy `.github/workflows/verdict.yml` into the fork.
4. Open a PR, break the build, or send an alert — Verdict runs unattended.

## What it does / does not do
Does: comment, label, open incident issues, open **draft** PRs with tests on `agent/*` branches.
Never: approve, merge, push to main, deploy, roll back, read secrets, message people.

## Results
- Trap Pack: _X of Y handled — see `tests/trap_pack/`_
- Kill switch stop time: _N s — see SAFETY.md_
- Cost per case: _measured — see traces_

## Languages
Full: Python, JavaScript/TypeScript. Experimental: Go, Java, Rust, Ruby.

## Docs
`AGENT.md` (how it works, models, tools) · `SAFETY.md` · `traces/` · `tests/`

## Team
_names_ · Licence: MIT
