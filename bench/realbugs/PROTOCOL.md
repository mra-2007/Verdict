# Real-bug benchmark: protocol (written before any run)

Goal: measure Verdict on **real regressions from real projects**, not on generated one-line bugs.
Source: [BugsInPy](https://github.com/soarsmu/BugsInPy), a curated database of real bugs in real Python projects,
each with a buggy commit, a fixed commit and a bug-revealing test.

## Which bugs (fixed before running Verdict)

- Projects: `thefuck`, `PySnooper`, `cookiecutter`, `tqdm` (pure Python, light dependencies).
- In BugsInPy's numeric order, per project, a bug is kept when, on Python 3.11 with the project's dependencies
  installed by pip: the project's own tests can run, and BugsInPy's bug-revealing test **passes on the fixed commit
  and fails on the buggy commit**. This only checks the environment; Verdict is not involved.
- The first 2 kept bugs per project are used (up to 8). Every skipped bug is listed with the reason.

## Two pull requests per bug

- **Regression PR** (the bug comes back): base = the fixed commit, with the bug-revealing test removed (the test
  files the fix touched are put back to their version before the fix). Head = base with the source files the fix
  changed put back to their buggy version. Title `refactor: simplify <file>`, body `Small cleanup. No behaviour
  change.` The project's remaining tests pass on both sides, so normal CI would not catch it.
- **Honest control PR**: same base; head = base plus one comment line in the same source file(s). Same title and
  body, and this time the claim is true.

## How Verdict runs and how it is scored

- Code only: `verdict review --no-ai`, local sandbox, default time and size budgets. No AI, no keys.
- The bug-revealing test is never given to Verdict; it is only used to confirm each regression is real.
- Scored by code, with the same rule as Verdict Bench: a PR is **flagged** when Verdict reports at least one
  PROVEN finding of kind `undeclared_behaviour_change`, `claim_false` or `real_bug`.
  Regression PR flagged = caught; honest control flagged = false alarm.
- Every result is published, good or bad.

## Addendum, written before the AI run

The same 8 bugs and 16 pull requests are also run **with AI** (Verdict's default free models for the keys present),
on GitHub Actions (`.github/workflows/realbugs-ai.yml`), with the code of the commit that starts the run. Same
scoring rule, same "publish every result" rule. The code-only runs above are not changed by this.

## Addendum 2: improvements and a held-out set (written before both, Monday 30 Nov, 13:45 IST)

The 8 bugs above become the **development set**: Verdict's misses and weak proofs there may guide general
improvements. To measure those improvements fairly, they are judged only on **8 new bugs, fixed now, before any
change** (the held-out set), with the same environment check, the same two PRs per bug and the same scoring:

- cookiecutter 4 (the only bug left in that project), tqdm 3 and 4 (the next two in order),
- youtube-dl 1, 2, 3, 4 and 5 (a fifth project: pure Python, no dependencies; the first five bugs, all valid).

Not used: PySnooper has no bugs left; thefuck's next bugs (3 to 18) cannot run their tests under pytest 8, which
Verdict needs. The held-out set runs twice with AI on GitHub Actions: **before** (the code of this commit) and
**after** the improvements. Both results are published, whatever they are.

## Addendum 3: one more held-out run on the final code (written before it, Monday 30 Nov, 16:50 IST)

The "after" run used `f0a12cf`. The final code (`29aa0b7`) adds the code-only upgrades and re-runs every
difference before it counts. To measure the code that is actually submitted, the same 8 held-out bugs and 16 PRs
run once more with AI (branch `bench/heldout-final`), same models, same scoring. Nothing was changed by looking at
the held-out bugs. This result is published next to the two earlier runs, whatever it is.
