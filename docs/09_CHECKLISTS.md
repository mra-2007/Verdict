# 09 — Checklists

## A. Before kickoff (today, before 11:30 PM) — no code
- [ ] All three registered individually on the Tally form (https://tally.so/r/zEjvlg) and joined the Discord
- [ ] Everyone read `Verdict_Team_Plan.pdf`, `01_DESIGN.md`, `02_INTERFACES.md`
- [ ] GitHub repo `softcheck` created (github.com/mra-2007/softcheck) (private until submission is fine); teammates added as collaborators
- [ ] A separate test GitHub repo name decided for live demos (e.g. `shopcart-demo`)
- [ ] Model API keys ready (at least two providers for fallback; free tiers OK) — stored only in a password manager / `.env` locally
- [ ] Python 3.11+, git, Node 18+, Docker installed on all laptops
- [ ] Optional perks claimed only if useful (Treg opt-in closes Nov 28)
- [ ] Prompts in `03_PROMPTS.md` reviewed by Ali
- [ ] Sleep plan agreed (shifts)

## B. First hour after kickoff
- [ ] Repo skeleton (layout from `01_DESIGN.md` §6), `.gitignore` with `.env`, secret scanner hook
- [ ] Copy `repo_templates/` files in (README draft, AGENT.md, .env.example, .agentware.toml, LICENSE)
- [ ] Stubs for every tool in `02_INTERFACES.md` §2 returning fake data
- [ ] Trace writer works (even with stubs)
- [ ] Download and read the Trap Pack
- [ ] First commit pushed

## C. Before submitting (Monday)
- [ ] Repo **public**, MIT `LICENSE` present
- [ ] README: what it is, 15-minute setup (tested by someone outside the team on a fresh machine/clone), `verdict demo`, live mode steps, honest limits
- [ ] `AGENT.md`: models, frameworks, tools used; what is AI vs code
- [ ] `SAFETY.md`: from `04_SAFETY.md`, with kill-switch timing result
- [ ] `.env.example` present, **no secrets anywhere in git history** (run the scanner on full history)
- [ ] `traces/` contains the demo traces + evidence files
- [ ] `tests/` passes; includes the agent test, kill-switch test, `tests/trap_pack/` results
- [ ] `.agentware.toml` with track and pitch
- [ ] Demo video ≤ 3:00, one full unattended run, unlisted YouTube link in README
- [ ] Every claim in README is visible in a trace
- [ ] Submission form: all registered members, Track 5, repo link, video link, partner challenges (if any)
- [ ] Submitted by 8 PM; resubmit before 11:30 PM only if clearly better
