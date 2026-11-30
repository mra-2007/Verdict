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
