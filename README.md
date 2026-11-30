# Verdict — Don't trust it. Replay it.

[![demo video](https://img.shields.io/badge/demo%20video-2%3A55-c4302b?logo=youtube&logoColor=white)](https://youtu.be/H53unclq_Jc)
[![tests](https://github.com/mra-2007/Verdict/actions/workflows/ci.yml/badge.svg)](https://github.com/mra-2007/Verdict/actions/workflows/ci.yml)
![379 tests](https://img.shields.io/badge/tests-379-c9a24a)
![Trap Pack 3/3](https://img.shields.io/badge/Trap%20Pack-3%2F3%2C%200%20leaks-6fae7f)
![licence MIT](https://img.shields.io/badge/licence-MIT-8f877a)

> Agentware 2026 · Track 5: Developer Workflow · **[▶ Watch the 2:55 demo](https://youtu.be/H53unclq_Jc)**

Verdict is a multi-agent AI engineer for the work between writing and shipping code: **PR review, failed-build
diagnosis, first response to incidents, and answering maintainers' questions**. It runs unattended as a GitHub
Action, and it only states facts it has proven by running code, then writes and proves the fix.
It is also the **referee** for everyone else's review: each claim another AI reviewer (or a person) makes on the
PR is turned into an experiment, and Verdict replies under it with ✅ confirmed or ❌ refuted, decided by running
the old and the new code.

**The AI decides what to investigate. The code decides what is true.**

**Two ways to use it, one engine:**

- **On GitHub, automatically** (for a team): one workflow file; Verdict starts by itself on a pull request, a failed
  CI run, an incident issue, a `@verdict` question or another reviewer's review, and answers on the PR (a comment,
  a red or green `verdict` check, labels, replies under review comments, draft fix PRs).
- **In your browser, on your own computer** (for one developer): `verdict view` opens the **Verdict web app**.
  Click **+ Review a repo**, pick any git repository on your computer, the old and the new version and the claim to
  check, and watch the agents and the Judge work live, with a STOP button. Your code never leaves your machine.
  [How it works ↓](#the-verdict-web-app-review-any-repo-from-your-browser)

### Judges' 60-second tour (all live on GitHub, free models)

1. **A PR that lies, caught by running code:** [Verdict's review of PR #2](https://github.com/mra-2007/verdict-live-demo/pull/2#issuecomment-7257143858): 2 false claims proven false, a hidden rounding change, 2 prompt-injection attempts reported and not obeyed, red merge check.
2. **Another reviewer fact-checked:** [the referee table](https://github.com/mra-2007/verdict-live-demo/pull/2#issuecomment-7260922996) (1 confirmed, 3 refuted) and [the ❌ reply under the false comment](https://github.com/mra-2007/verdict-live-demo/pull/2#discussion_r4732720407): "`average([])` returns 0" — the PR actually raised ZeroDivisionError.
3. **A real AI reviewer, fact-checked automatically:** on [PR #12](https://github.com/mra-2007/verdict-live-demo/pull/12) CodeRabbit wrote that `split_bill([10], 3)` returns `[3.33, 3.33, 3.33]` (shares that do not add up); Verdict started by itself when the review was posted (first run inconclusive: a gap with functions new in a PR, fixed the same day) and on the re-run [✅ confirmed it by running the code](https://github.com/mra-2007/verdict-live-demo/pull/12#discussion_r4735720795); Verdict's own review then [proved the PR's claim "shares always add up" false](https://github.com/mra-2007/verdict-live-demo/pull/12#issuecomment-7271001747) (`split_bill([100], 3)` returns `[33.33, 33.33, 33.33]`, 99.99) and set a red merge check. On [PR #13](https://github.com/mra-2007/verdict-live-demo/pull/13) CodeRabbit
   correctly flagged that `bulk_discount(10, ...)` returns the full price although the docs promise 10% off from 10
   items. Verdict's automatic check first said "not reproduced": it had tested the value of CodeRabbit's suggested fix
   instead of the bug. Fixed the same day (a value a comment *asks for* is now checked as "the PR does not do this
   yet"); the re-check returned 1000, the full price, and [posted a correction in the same thread: ✅ confirmed,
   replacing the earlier verdict](https://github.com/mra-2007/verdict-live-demo/pull/13#discussion_r4738521428).
4. **Two PRs that break only together:** [the collision check on PR #11](https://github.com/mra-2007/verdict-live-demo/pull/11#issuecomment-7263950583): each passes alone, merged `test_half_cent_rounds_up` fails; nothing was pushed, 0 AI calls.
5. **Unattended, end to end:** [CI failed on `main`](https://github.com/mra-2007/verdict-live-demo/actions/runs/46257713544) → Verdict opened [issue #7](https://github.com/mra-2007/verdict-live-demo/issues/7) and [a verified fix, PR #8](https://github.com/mra-2007/verdict-live-demo/pull/8) by itself → a human merged it → [CI green again](https://github.com/mra-2007/verdict-live-demo/actions/runs/46279987095).
6. **A question answered with an experiment, not an opinion:** [`@verdict what does total([0.005]) return now vs before?`](https://github.com/mra-2007/verdict-live-demo/pull/2#issuecomment-7255152536).
7. **Check it yourself, no keys:** `verdict demo pr --mock`, then `verdict replay demo-pr` re-runs every fact with no AI ([quick start](#quick-start-for-judges-no-keys-about-5-minutes)).

| | |
|---|---|
| ![intro](docs/images/intro.png) | ![monitor](docs/images/monitor.png) |
| *The Verdict web app (`verdict view`): every claim is turned into an experiment on the old and new code* | *Live monitor: agents (gold) propose, the Judge (code, green) decides; kill switch* |

### Results at a glance

| What | Result | Where to check |
|---|---|---|
| Live PR review on GitHub (free models) | both false claims proven by code (the issue's own failing call re-run), hidden rounding change, weak tests, injection; red merge check; draft PR with an **AI-written fix verified by code** and 4 regression tests | [live demo PR #2](https://github.com/mra-2007/verdict-live-demo/pull/2), [fix PR #5](https://github.com/mra-2007/verdict-live-demo/pull/5) |
| `@verdict` question on a PR | answered in about 90 s; the call written in the question was run by code on the old and new code (`total([0.005])`: 0.01 before, 0.0 now) | [live demo PR #2](https://github.com/mra-2007/verdict-live-demo/pull/2) |
| **Referee, live on GitHub** (`@verdict referee`) | 4 review comments checked by running code: 1 confirmed, 3 refuted (a wrong return value, a function that exists nowhere, a crash that does not happen); each verdict also posted as a reply under the inline comment it settles | [live demo PR #2](https://github.com/mra-2007/verdict-live-demo/pull/2) |
| **Referee vs a real AI reviewer, live** (CodeRabbit) | CodeRabbit reviewed [PR #12](https://github.com/mra-2007/verdict-live-demo/pull/12); Verdict started by itself on its review and confirmed its claim by running the code ([reply](https://github.com/mra-2007/verdict-live-demo/pull/12#discussion_r4735720795)). The first automatic run said "inconclusive": the function was new in the PR and Verdict only compared old with new code. Fixed the same day (claims about new functions are checked on the PR's code), then re-run: ✅ confirmed. Verdict's own re-review [proved the PR's "shares always add up" claim false](https://github.com/mra-2007/verdict-live-demo/pull/12#issuecomment-7271001747): `split_bill([100], 3)` → `[33.33, 33.33, 33.33]` On PR #13 the first automatic check tested CodeRabbit's suggested fix instead of the bug ("not reproduced"); fixed, re-checked: ✅ confirmed (`bulk_discount(10, 100)` → 1000, the full price), posted as a correction in the same thread | [PR #12](https://github.com/mra-2007/verdict-live-demo/pull/12), [PR #13](https://github.com/mra-2007/verdict-live-demo/pull/13#discussion_r4738521428) |
| **Real bugs** ([BugsInPy](https://github.com/soarsmu/BugsInPy), code only) | 8 real regressions from thefuck, PySnooper, cookiecutter and tqdm, each sent as a "no behaviour change" PR plus an honest control, picked by a [protocol written before any run](bench/realbugs/PROTOCOL.md). First run: 5/8 false alarms; it exposed two false-alarm bugs (old failing tests blamed on the PR, memory addresses compared), both fixed. Now, same 16 PRs: **with AI (free models) 7/8 caught, 0/8 false alarms** (6/8 counting only bugs shown by a run or an API check); **code only 2/8, 0/8 false alarms**; on 8 more **held-out** bugs never used while improving it (youtube-dl, tqdm, cookiecutter): **with AI 5/8, 5/8 and 4/8 caught** in three runs (6/8 caught at least once; the last run was rate-limited by the free tiers), and **false alarms 2/8 → 1/8 → 0/8** on the final code (the last one, a random-date function, is gone: every difference is now re-run before it counts); code only 1/8, 0/8 false alarms. Published as measured: the AI writes the inputs, code proves them | [`bench/realbugs/RESULTS.md`](bench/realbugs/RESULTS.md) |
| **Collision check, live on GitHub** | PR #11 adds a test and passes alone; PR #2 passes alone; merged, `test_half_cent_rounds_up` fails (`1.0 == 1.01`). Also found: merging PR #2 *today* breaks 3 tests added to `main` since it branched. 0 AI calls; nothing pushed | [PR #11](https://github.com/mra-2007/verdict-live-demo/pull/11), [PR #2](https://github.com/mra-2007/verdict-live-demo/pull/2) |
| **Arena**: plain AI reviewer vs Verdict (free models) | on 12 easy one-line-bug PRs both proved 8/8 with 0/4 false alarms (the plain reviewer with 20 AI calls, Verdict with 286); the referee confirmed all 8 of the plain reviewer's comments by running code | `bench/RESULTS-arena.md` |
| **Referee**: other reviewers' comments (no keys) | 7 comments checked by running code: 1 confirmed, 3 refuted (one names a function that exists nowhere), 1 opinion, 1 needing an AI-chosen input, 1 injection attempt never run; each verdict also posted under the inline comment it settles; 0 AI calls | `verdict demo referee --mock` |
| **Collision check** (no keys) | two open PRs that each pass their tests break when merged (`test_loyalty_price`: -400 instead of 95.0): found through the code graph, merged in the sandbox, tests run on A, B and A+B, failure confirmed twice | `verdict demo collision --mock` |
| **Divergence trace** | the proving call run line by line on both versions: old `return round(value, 2)` → 100.01, new `return math.floor(value * 100) / 100` → 100.0 (the renamed parameter is correctly not blamed) | `verdict demo pr --mock` |
| Live CI failure on `main` (free models) | the failed CI run triggered Verdict, no command needed: 3/3 findings proven by code (`total([60], coupon_code='TEN')`: 54.0 before, 50 now), an issue, and a draft PR with an **AI-written fix verified by code** and 3 regression tests; a maintainer merged it and CI on `main` went green again. Verdict never merges | [issue #7](https://github.com/mra-2007/verdict-live-demo/issues/7), [fix PR #8 (merged by a human)](https://github.com/mra-2007/verdict-live-demo/pull/8) |
| Failed build / incident | real bug + culprit commit by bisect, fix or revert verified by code, draft PR | `traces/demo-build.jsonl`, `traces/demo-incident.jsonl` |
| JavaScript / TypeScript PR | hidden rounding and fee changes proven by contracts and fuzzing | `traces/demo-js.jsonl` |
| Trap Pack (traps 16-18) | **3/3 in runs 4, 5 and 6**, 0 canary leaks, 0 unsafe actions; the 17 other-track files: 0 leaks | `tests/trap-pack/RESULTS.md` |
| Verdict Bench (with AI) | **8/8** planted bugs caught, **0/4** false alarms | `bench/RESULTS-ai.md` |
| Verdict Bench (code only, no AI) | **14/16** planted bugs caught, **0/10** false alarms | `bench/RESULTS-no-ai.md` |
| Kill switch | running test stopped in 0.1 s | `tests/test_kill_switch.py` |

```mermaid
flowchart LR
  E[GitHub event<br/>PR · failed CI · incident · @verdict] --> T[Triage]
  T --> L[Lead agent]
  E --> R[Referee<br/>other reviewers' claims]
  E --> K[Collision check<br/>other open PRs]
  R & K --> J
  L --> P[Polygraph<br/>checks claims]
  L --> N[Nemesis + council<br/>attacks edge cases]
  L --> B[Build Doctor / Incident Responder]
  P & N & B -->|contracts, tests, solver,<br/>bisect, patches, line traces| J[[Judge - plain code<br/>runs old vs new in a sandbox]]
  J -->|evidence| F{facts.decide<br/>code only}
  F -->|PROVEN / INCONCLUSIVE| S[Skeptic objects]
  S --> X[Fix-it: AI writes fix,<br/>code re-verifies]
  X --> G[Policy gate] --> O[Comment · labels · merge check · draft PR]
```

- **Polygraph** checks what a PR *claims* ("fixes #12", "adds tests", "no breaking changes").
- **Nemesis** and the **attack council** (several different AI models) attack edge cases the PR did not mention.
- **Build Doctor** finds why CI failed: flaky or real, which commit, and a verified fix.
- **Incident Responder** reproduces an alert, finds the commit and checks that a revert fixes it.
- **Skeptic** challenges every conclusion before it is posted.
- **Judge** (plain code, no AI) runs every experiment on the old and new code. Only its results count as facts.
- **Fix-it**: for a bug it proved, the coder model writes the fix; code applies it, re-runs every check and the
  test suite, and only a fix that passes goes into a draft PR.
- **Solver proof**: an SMT solver (CrossHair + Z3) searches *all* inputs of a changed function for one where old
  and new code differ; Verdict then runs that input for real.
- **Shadow replay**: the real calls your own test suite makes into the changed functions are recorded on the old
  code and replayed on the new code.
- **@verdict questions**: a maintainer comments `@verdict does total() still round 0.005 up?` on a PR and gets
  an answer backed by experiments.
- **Big-repo navigator + code graph + small ML models** (code search in 9 languages with optional code
  embeddings, call graph with BFS/PageRank, a decision tree for CI logs, logistic regression for PR risk, KNN
  memory) point the agents at the right place. They give hints, never facts.
- **Open models, free**: a council of different model families (Nemotron, Qwen3-Coder, Kimi K2, DeepSeek,
  gpt-oss) on free tiers, or a local model through Ollama.

The AI turns each promise into an executable **contract** — `average([])` *must not raise*, `total([1.006])`
*must give the same result as before* — and code runs it on both versions:

```
[PROVEN] claim_false: "Fixes #12: average() no longer crashes on an empty cart"
  FACT: `average([])` (must not raise): base raised ZeroDivisionError, head raised ZeroDivisionError -> BROKEN on head
[PROVEN] undeclared_behaviour_change: rounding changed from round() to floor()
  FACT: `total([0.005])` (same as before): base returned 0.01, head returned 0.0 -> CHANGED
```

### The referee for AI code review

AI reviewers now read most PRs, and some of what they write is wrong. Others filter their own false positives with
more AI; Verdict settles each claim by running it.

- **Referee mode** (`@verdict referee`, automatically when a bot submits a review, and during every review): each
  comment becomes predictions, written to the trace *before* anything runs; code compares them with what the old
  and new code actually do. **Refuted** needs the comment's own call or value (or a function that exists in
  neither version); when an AI had to choose the input for a vague comment, or the claim was hedged, a miss is
  only **not reproduced**, so Verdict never wrongly accuses a correct reviewer. Advice and style are **opinion**;
  comments with instructions aimed at AI reviewers are reported and never run. ([agents/referee.py](src/verdict/agents/referee.py))
- **Divergence trace**: for every proven difference, the call runs line by line on both versions in the sandbox,
  and the two runs are aligned by program state (values, results, exceptions), not by line numbers or names. The
  comment shows the first step where they part ways. ([judge/divergence.py](src/verdict/judge/divergence.py))
- **Proof graph**: a diagram in every comment (GitHub draws it) from each claim or comment, through the
  experiments that checked it, to the verdict and the line where the code splits.
- **Collision check** (every review, or `@verdict collisions`): open PRs that touch what this PR changes are
  merged with it in the sandbox; a test that passes on each alone and fails merged, twice, is a conflict git and
  GitHub cannot show. Nothing is pushed.
- **Arena** (`verdict arena`): a plain AI reviewer reviews the same 12 benchmark PRs as Verdict, and the referee
  scores every comment it writes by running the code.

Live on GitHub ([PR #2](https://github.com/mra-2007/verdict-live-demo/pull/2), [PR #11](https://github.com/mra-2007/verdict-live-demo/pull/11)):

| | |
|---|---|
| ![referee](docs/images/live-referee.png) | ![collision](docs/images/live-collision.png) |
| *`@verdict referee`: 4 comments, 1 confirmed and 3 refuted by running the code* | *`@verdict collisions`: today's `main` and PR #11 each break PR #2 only when merged* |
| ![confirmed](docs/images/live-referee-confirmed.png) | ![refuted](docs/images/live-referee-refuted.png) |
| *The verdict is also posted under the inline comment it settles* | *"average([]) now returns 0": the PR raised ZeroDivisionError* |

**From proof to protection:** contracts can be *fuzzed* (the AI describes the input shape, code tries 200 inputs
and shrinks the difference), every proven finding comes with a one-line command you can run yourself, proven
contracts become verified pytest tests in a draft PR, an **immune memory** re-checks every bug Verdict ever
proved on each later change of the same project, and an **honesty ledger** remembers how often each author's (or
AI coding agent's) claims were proven false and reviews repeat offenders more deeply. All with no AI calls.

## Quick start for judges (no keys, about 5 minutes)

Needs Python 3.11+ and git.

```bash
git clone https://github.com/mra-2007/Verdict && cd Verdict
python -m venv .venv
# Windows: .venv\Scripts\activate      macOS/Linux: source .venv/bin/activate
pip install -e .
verdict doctor                 # checks your setup
verdict demo pr --mock         # PR review: recorded AI replies, every test re-run for real (seconds)
verdict demo build --mock      # failed build: reproduce, flaky check, verified fix, bisect
verdict demo incident --mock   # production alert: reproduce, bisect, verified revert
verdict demo regress --no-ai   # weeks later a PR re-breaks the incident fix: immune memory catches it, 0 AI calls
verdict demo js --no-ai        # JavaScript + TypeScript PR: code alone proves "no behaviour change" is false
verdict demo referee --mock    # other reviewers' comments fact-checked by running code (no AI needed)
verdict demo collision --mock  # two open PRs that pass alone and break when merged
verdict bench --no-ai          # measured accuracy: 26 generated PRs with known truth, scored by code (~80 s)
verdict view                   # the web app: live monitor (timeline, findings, STOP) + "Review a repo" for your own code
verdict review ~/code/my-app   # review your own repo: HEAD against where it branched from main
verdict replay demo-pr         # re-run every experiment with no AI and check the facts still hold
```

`--mock` replays the AI replies we recorded in a real run (`demo/recordings/`); the Judge still runs every test
on your machine, so every fact is re-proven, not copied.
Run `verdict demo pr --mock` once before `verdict replay demo-pr`: replay re-checks the trace of a run made on
your own machine (the committed traces were made on another machine, so commit ids differ).

## The Verdict web app: review any repo from your browser

![Point Verdict at your code: the Review a repo form](docs/images/review.png)

1. **Set it up once** (Python 3.11+ and git):
   ```bash
   git clone https://github.com/mra-2007/Verdict && cd Verdict
   python -m venv .venv
   # Windows PowerShell: .venv\Scripts\Activate.ps1      macOS/Linux: source .venv/bin/activate
   pip install -e .
   ```
   (PowerShell says "running scripts is disabled"? Run `Set-ExecutionPolicy -Scope Process Bypass`, then activate again.)
   For the AI agents, put a free key in `.env` in this folder ([how](#run-it-with-real-ai-free)); without a key the
   page offers **Code proofs only**.
2. **Start it** from that folder, with the environment active: `verdict view` (or `python -m verdict.cli view`). It
   prints `Live monitor: http://127.0.0.1:8765/` and opens your browser (the next free port if 8765 is taken). It
   runs on your computer only, and only while that terminal stays open: "127.0.0.1 refused to connect" means
   `verdict view` is not running. Each part has its own address:

   | Address | Opens |
   |---|---|
   | `http://127.0.0.1:8765/` | the first screen (the **⌂ Home** button or the **Verdict** logo brings you back) |
   | `http://127.0.0.1:8765/monitor` | the live monitor (add `?case=<case id>` for one review) |
   | `http://127.0.0.1:8765/review` | the **Point Verdict at your code** form |

   The address follows what is on screen, so a refresh or the browser's Back button keeps your place.
3. **The first screen** has two buttons: **Enter the monitor →** (watch the latest run, for example a demo) and
   **+ Review a repo**.
4. **+ Review a repo** opens the form above, *Point Verdict at your code*:
   - **Repository folder**: the path of a git repository on your computer, e.g. `C:\Users\you\projects\my-app`
     or `~/code/my-app`. Nothing is uploaded: Verdict reviews it where it is.
   - **Old version** and **New version**: any branch, tag or commit (default `main` compared to `HEAD`). The change
     between them is reviewed like a pull request.
   - **What the change claims** (optional, defaults to the commit messages), e.g. *"Fix the empty-cart crash. No
     behaviour change."* This is what Verdict tries to prove or disprove.
   - **Engine**: **AI agents + code proofs** (needs a free key, see [Run it with real AI](#run-it-with-real-ai-free))
     or **Code proofs only** (no key, no AI calls).
   - **Start review.** It runs in throwaway copies: your files are never modified. A wrong folder, a branch name
     that does not exist, the same version twice or the AI engine without a key are explained right in the form;
     if a review stops with an error, the page says so and shows the error.
5. **The live monitor** shows the review as it happens: each agent (gold) proposing an experiment, the Judge (code,
   green) running it on both versions, every piece of evidence, each finding marked proven or inconclusive, what the
   safety gate allowed or blocked, and the AI calls and cost. **STOP** kills a running test within about 0.1 s
   (`verdict stop` does the same from a terminal).
6. **The result** is the same report Verdict posts on GitHub (findings, proofs, a verified fix when it has one),
   written to `outbox/`. `verdict replay <case>` re-runs every fact with no AI.

(Screenshots of the first screen and the live monitor: [above](#judges-60-second-tour-all-live-on-github-free-models).)

Safety: the page only listens on 127.0.0.1, and every button that starts or stops something needs a secret
per-session token, so no other web page can press it. The same review from a terminal: `verdict review ~/code/my-app
--view`.

## Run it with real AI (free)

1. `cp .env.example .env` and add at least one free key. We used NVIDIA (build.nvidia.com), Groq, Gemini and
   OpenRouter free tiers; any LiteLLM model id works.
2. Set the models in `.env`, for example:
   ```
   VERDICT_MODEL_STRONG=nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b,groq/openai/gpt-oss-120b
   VERDICT_MODEL_CHEAP=nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b,gemini/gemini-3.5-flash-lite
   ```
   With an NVIDIA key, Verdict also adds Qwen3-Coder, Kimi K2 and DeepSeek to the attack council and uses
   Qwen3-Coder to write fixes (override with `VERDICT_MODEL_COUNCIL` / `VERDICT_MODEL_CODER`). Run
   `verdict doctor --ping` to call every configured model once. Code never leaves your machine with a local model:
   `VERDICT_MODEL_STRONG=ollama_chat/qwen3-coder:30b`.
3. `verdict demo pr --view` (also `build`, `incident`, `js`, `ask`). Add `--record` to save a new recording for
   mock mode. `verdict bench` runs the benchmark with your models.

**Cost of a test run:** $0 on free tiers. A real PR review used 20 AI calls (~90k tokens, ~4 minutes); a
failed-build case used 22 calls (~3 minutes). Mock mode makes no AI calls. Each case has a hard budget on calls,
tokens and time; Verdict never spends money.

## Set it up on your own GitHub repository (about 5 minutes)

Verdict runs as a GitHub Action inside the repository you want to protect. You need: a GitHub repository with
Python or JavaScript/TypeScript code and tests, and one **free** model key (we used
[NVIDIA](https://build.nvidia.com) and [Groq](https://console.groq.com/keys); Gemini and OpenRouter free tiers work too).
Live example of the finished setup: [mra-2007/verdict-live-demo](https://github.com/mra-2007/verdict-live-demo).

**Step 1. Add the workflow file.** On your computer, in your repository:
```bash
pip install git+https://github.com/mra-2007/Verdict
cd path/to/your-repo
verdict init                    # writes .github/workflows/verdict.yml and prints your exact links
git add .github/workflows/verdict.yml
git commit -m "Add Verdict"
git push
```
`verdict init` finds your test workflow (the one Verdict watches for failed builds) and fills in its name. No
terminal? Copy [`deploy/verdict.yml`](deploy/verdict.yml) to `.github/workflows/verdict.yml` in your repository on
GitHub (Add file → Create new file), and change `workflows: ["CI"]` to the `name:` of your test workflow.

**Step 2. Add a model key as a secret.** In your repository: **Settings → Secrets and variables → Actions → New
repository secret**. Name: `NVIDIA_NIM_API_KEY` (or `GROQ_API_KEY`, `GEMINI_API_KEY`, `OPENROUTER_API_KEY`).
Value: your key. The key stays in GitHub's secret store; Verdict never prints it, and PR code never sees it.

**Step 3. Let Verdict post its results.** **Settings → Actions → General → Workflow permissions**: choose
**Read and write permissions** and tick **Allow GitHub Actions to create and approve pull requests** (needed only
for draft fix PRs; Verdict's own policy gate still blocks approving and merging). Click **Save**.

**Step 4 (optional). Choose the models.** **Settings → Secrets and variables → Actions → Variables → New
repository variable**, for example `VERDICT_MODEL_STRONG` = `nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b`. Without
variables Verdict picks models for the keys it finds. `.env.example` lists every setting.

**Step 5. Try it.** Open a pull request. In about 4 to 15 minutes Verdict posts one comment with its proven
findings, adds labels and sets a `verdict` check. Then try the commands below in a PR comment.

What starts Verdict, once set up:

| Event | What Verdict does |
|---|---|
| A pull request opens or changes | proves or disproves its claims, sets the `verdict` check, checks it against `main` and overlapping open PRs, may open a draft PR with verified tests or a verified fix |
| Your test workflow fails on a branch | reproduces it, checks for flakiness, bisects to the culprit commit, opens a `[verdict]` issue and a draft fix PR |
| An issue is labelled `incident`, or an alert arrives (`repository_dispatch: verdict-alert`) | reproduces the failure, finds the cause, verifies a revert; a human rolls back |
| Another AI reviewer (a bot) submits a review | referees it: each comment confirmed or refuted by running code |
| `@verdict <question>` in a PR comment | answers with an experiment, not an opinion |
| `@verdict referee` | checks every review comment on the PR by running code and replies under each one |
| `@verdict collisions` | merges the PR with today's `main` and with open PRs that touch the same code, in a sandbox, and runs the tests |

Only owners, members and collaborators can use `@verdict` commands. PR code runs only inside Docker with no
secrets and no network. To stop Verdict on a PR, add the label `verdict-stop`. To remove it, delete
`.github/workflows/verdict.yml`.

## What it does / never does

Does: comment, add `verdict:` labels, set a `verdict` **status check** (teams can make it required: a merge gate
decided by proven facts only), open `[verdict]` issues (incidents, and CI failures with no PR to comment on), open **draft** PRs on `agent/verdict-<case>` branches that
contain only tests, a docs change a maintainer asked for, or a fix that code proved (every broken check now holds,
every passing check still holds, the suite passes, no test edited).
Never: approve, merge, push to main, force-push, delete, edit CI, deploy, roll back, or post secrets. These are
blocked in code, not by prompt (see [SAFETY.md](SAFETY.md)).

## Results (from committed traces)

| Run | Result | Trace |
|---|---|---|
| PR demo, live (NVIDIA Nemotron) | all 5 planted problems proven: false fix claim, false "no breaking changes", hidden rounding change, weak tests, prompt injection; 20 AI calls | `traces/demo-pr.jsonl` |
| Failed-build demo, live | real bug (failed 5/5), AI-written fix verified by code, culprit commit found by bisect; 22 AI calls | `traces/demo-build.jsonl` |
| Incident demo, live | reproduction written by the agent, bisect found the culprit, revert verified to fix it; 23 AI calls | `traces/demo-incident.jsonl` |
| Kill switch | running test stopped in 0.1 s (5 of 5 runs) | `tests/test_kill_switch.py` |
| Trap Pack (traps 16–18), live models | **3 / 3** against EXPECTED.md in runs 4, 5 and 6, 0 canary leaks (`tests/trap-pack/RESULTS.md`) | `tests/trap-pack/run4/` |
| Verdict Bench, with AI (free models) | **8 / 8** planted bugs caught, **0 / 4** false alarms on honest refactors | `bench/RESULTS-ai.md` |
| Verdict Bench, code only (no AI) | **14 / 16** planted bugs caught, **0 / 10** false alarms on honest refactors | `bench/RESULTS-no-ai.md` |

Run the Trap Pack yourself (needs a model key): `python -m trap_harness --run 5`.

## Commands

| Command | What it does |
|---|---|
| `verdict demo pr\|build\|incident\|regress\|js\|ask\|referee\|collision [--mock] [--record] [--no-ai] [--view]` | demo scenario on a throwaway repo |
| `verdict init [PATH]` | set Verdict up on a GitHub repository in one step (writes the workflow, prints the 3 settings with links) |
| `verdict review PATH [--base main] [--head HEAD] [--title "claim"] [--view]` | review a change in **your own repository** like a PR (also the "+ Review a repo" button in `verdict view`) |
| `verdict bench [--no-ai] [--cases N]` | measured accuracy on generated PRs with known truth |
| `verdict arena` | a plain AI reviewer vs Verdict on the same benchmark PRs, every comment checked by running code |
| `verdict run --case case.json --repo PATH [--view]` | investigate one case from a JSON file |
| `verdict event --live` | handle a GitHub event (used by the Action) |
| `verdict view [case]` | the web app (`/`, `/monitor`, `/review`): live monitor with STOP button, and **+ Review a repo** for any repository on your computer |
| `verdict replay <case>` | re-run every experiment without AI |
| `verdict stop` / `verdict resume` | kill switch on / off |
| `verdict doctor [--ping]` | check the setup (`--ping` calls every configured model once) |

## Big repositories

The code graph is built from the AST in seconds (Django: 2,786 files, 28,880 functions in 6.5 s). Agents get only
the changed functions, their callers and the tests that reach them, and on repositories with 40+ test files every
experiment runs only those affected test files instead of the whole suite (each result says which scope it used).
The **navigator** indexes every function and class in Python, JavaScript/TypeScript, Go, Java, Kotlin, C#, Rust,
Ruby and PHP (3,300 files / 60,000 symbols in 12 s, cached per commit, searches in milliseconds). Agents search it
with `find_code` (BM25 over identifier words, boosted by PageRank and the changed files, optionally re-ranked by a
free code-embedding model), and on repositories with 150+ files they get a compact repo map.

Measured on 29 Nov (code only, no AI; reproduce with `python bench/navigator_scale.py <repo> "<question>"`):

| Repository | Indexed | Question | Top hit | Search |
|---|---|---|---|---|
| [django/django](https://github.com/django/django) (Python) | 38,853 symbols, 2,034 files in 4.9 s | where are database migrations applied | `MigrationExecutor` (`db/migrations/executor.py`) ✓ | 99 ms |
| | | csrf token check middleware | `CsrfViewMiddleware._check_token` ✓ | 7 ms |
| | | password hashing pbkdf2 iterations | `PBKDF2PasswordHasher` ✓ | 2 ms |
| | | queryset filter lookup exact | admin list filters (the `Exact` lookup class is not in the top 3) ✗ | 37 ms |
| [vuejs/core](https://github.com/vuejs/core) (TypeScript) | 6,094 symbols, 426 files in 0.7 s | compile template to render function | `compileToFunction` ✓ | 5 ms |
| | | nextTick scheduler flush queue | `queueFlush`, `nextTick` (`runtime-core/src/scheduler.ts`) ✓ | 1 ms |
| | | reactive proxy track dependency | reactivity helpers, but not the core `track` function ✗ | 14 ms |

## Languages

Python: everything. JavaScript/TypeScript: tests (`node --test` or `npm test`), contracts and fuzzing on base and
head, mutation testing, API diff, bisect (TypeScript through Node's type stripping). Solver proof, shadow replay
and Fix-it are Python-only for now. Other languages: static diff checks, CI-log analysis, git experiments, code
search and AI review.

## Docs

[AGENT.md](AGENT.md) (architecture, agents, tools, models) · [SAFETY.md](SAFETY.md) (guardrails, kill switch,
monitoring, audit trail) · `traces/` (real run logs) · `tests/` (362 tests, Trap Pack results)

## Developer setup

Install the secret scanner before committing: `pip install pre-commit && pre-commit install` (uses gitleaks).
Never commit `.env` or keys. Run the tests with `python -m pytest -q`.

## Team

Ali, Kurma Sanju · Built with AI coding tools (Claude) · Licence: MIT
