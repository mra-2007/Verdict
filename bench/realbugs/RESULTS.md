# Real-bug benchmark: results

Protocol: [`PROTOCOL.md`](PROTOCOL.md), committed before any run (commit `1f409f5`). Bugs come from
[BugsInPy](https://github.com/soarsmu/BugsInPy) (commit `11c5f1e`). Each bug becomes two pull requests on the
project's own history: a **regression PR** that quietly brings the bug back ("Small cleanup. No behaviour change.",
the bug-revealing test removed, every remaining test green) and an **honest control** (one comment line, same text).

## The 8 bugs (picked by the protocol's rule, before Verdict ran)

| Bug | What the regression PR brings back |
|---|---|
| thefuck 1 | `pip_unknown_command` rule: the regex for pip's "unknown command" error only accepts lowercase letters again |
| thefuck 2 | `get_all_executables()`: splits `PATH` on `:` instead of `os.pathsep` |
| PySnooper 2 | `Tracer` loses its `custom_repr` option; source files read as ASCII instead of UTF-8 |
| PySnooper 3 | `get_write_function()` writes to an undefined name (`output_path`) when given a file path |
| cookiecutter 2 | `find_hook()` returns only the first hook script instead of all of them |
| cookiecutter 3 | `read_user_choice()` lets click print the choices a second time |
| tqdm 1 | `tenumerate(start=...)`: `start` goes to the progress bar instead of to `enumerate` |
| tqdm 2 | progress-bar text with ANSI colour codes is trimmed without its reset code |

Skipped by the rule (environment, decided before any Verdict run): PySnooper 1 (its test module cannot load on
Python 3.11) and cookiecutter 1 (the bug-revealing test also passes on the buggy code in this environment).

## Results, code only (no AI, no keys)

| Run | Verdict code | Regressions caught | False alarms on honest controls |
|---|---|---|---|
| 0 | v1.1 | — (crashed on Python 3.11: a 3.12-only f-string, fixed in `2f222cb`) | — |
| 1 | v1.1 + that fix | 4 / 8 | **5 / 8** |
| 2 | + tests that already fail on the old code are no longer blamed (`2f222cb`) | 3 / 8 | 0 / 8 |
| 3 | + a new memory address is no longer "changed behaviour" (current `main`) | **1 / 8** | **0 / 8** |

Raw results: [`code-only/run1`](code-only/run1), [`run2`](code-only/run2), [`run3`](code-only/run3).

**What happened, honestly.**

- **Run 1 had 5 false alarms in 8 honest PRs.** Test modules that cannot load in this environment (for example
  thefuck's shell tests under pytest 8) failed on the old *and* the new code, but Verdict only looked at the new
  code and reported "existing tests fail on the new code" for a one-line comment. Fixed: a failing test counts only
  if it passed on the old code. That also removed one of run 1's "catches" (thefuck 2), which had the same cause.
- **Two more of run 1's catches were right for the wrong reason.** For PySnooper 3 and tqdm 1, Verdict compared
  `<enumerate object at 0x7f...>` on base and head; the memory address differs on every run, so it looked like
  changed behaviour. The real bugs were not found. Fixed: values are compared without memory addresses. Left alone,
  this would have raised false alarms on any function that returns an object.
- **Run 3: 1 of 8 caught, 0 false alarms.** The catch is real: PySnooper 2 removes the public `custom_repr`
  parameter of `Tracer`, and Verdict's API check proves it. The other 7 need inputs that only an agent would
  write (thefuck's rules take `Command` objects; tqdm needs `list(tenumerate(..., start=1))`). Without AI, Verdict
  only has the project's own tests and generic inputs (`[]`, `0`, `'a'`), so this is the floor, not the product.
- **Why it was worth it:** the toy benchmarks never showed these two false-alarm bugs. Real projects did, and
  both are now fixed with regression tests.

## Code only, after general improvements (Addendum 2: development set + held-out set)

Improvements guided only by the development set's misses, then judged on the 8 held-out bugs, which were chosen and
run with the old code (`f0a12cf`) first. All 32 PRs re-run with the final code, same scoring.

| Set | Before | After | False alarms before → after |
|---|---|---|---|
| Development (the 8 bugs above) | 1 / 8 (run 3) | **2 / 8** | 0 / 8 → **0 / 8** |
| **Held-out** (cookiecutter 4, tqdm 3–4, youtube-dl 1–5) | 1 / 8 | **1 / 8** | 0 / 8 → **0 / 8** |

Raw results: [`code-only/run4-dev`](code-only/run4-dev), [`heldout-before`](code-only/heldout-before),
[`heldout-after`](code-only/heldout-after).

**Honest reading: code-only catch rate on unseen bugs did not go up.** The new dev-set catch (tqdm 2, found by
replaying recorded calls with varied inputs) did not carry over to the held-out bugs. What the improvements did:

- **Tests that never ran now run.** youtube-dl's full suite downloads from the internet and never finished in time,
  so Verdict learned nothing from it ("old tests could not run"). Now, when the suite times out, Verdict runs the
  test files that import the changed code (`test_utils.py`: about 5 s) and says so in the result. The tests then
  ran and passed, because the bug-revealing test was removed: these bugs need inputs nobody had written yet.
- **One false alarm found and fixed.** In an earlier run with the new code, tqdm 2's honest PR (one comment line)
  was flagged: a test left a progress bar open and broke later tests at random. Now a failing old test counts only
  if it also fails **alone** on the new code and passes **alone** on the old code. False alarms: 0 / 16.
- Also added: test files named `tests_*.py` are found; iterators are compared by their values; a function's own
  constants are tried as inputs; recorded calls are replayed with varied inputs; results that differ between two
  runs of the same code are dropped.

Most real regressions are only visible with inputs someone has to think of (`start=5`, an ANSI string, a `Command`
object). Without AI, nothing writes those inputs; that is the job of the agents (next section).

## With AI (free models, GitHub Actions, same 16 PRs, same scoring)

**7 / 8 regressions caught, 0 / 8 false alarms.** Verdict code of commit `28a4cc0`, free models (Nemotron, MiniMax, gpt-oss), about 10–12
minutes per regression PR. Raw results: [`with-ai`](with-ai).

| Bug | Regression PR | How it was proven (by code) | Honest control |
|---|---|---|---|
| thefuck 1 | caught | a test written by an agent (an uppercase pip command) passes on base, fails on the PR, 3 runs of 3 | clean ("no behaviour change" verified) |
| thefuck 2 | caught, **weakly** | only a code-pattern check (`PATH.split(':')`): the bug is Windows-only, and on Linux both versions behave the same | clean |
| PySnooper 2 | caught | public API: `Tracer(custom_repr=...)` removed | clean |
| PySnooper 3 | caught | an agent's test: `NameError` on the PR when the output is a file path, passes on base, 3 of 3 | clean |
| cookiecutter 2 | **missed** (inconclusive) | the agents suspected the hook change but no experiment showed it | clean |
| cookiecutter 3 | caught | an agent's test: `show_choices=False` passed on base, missing on the PR, 3 of 3 | clean |
| tqdm 1 | caught | `tenumerate([1,2,3], start=5)`: an enumerate on base, `TypeError` on the PR | clean |
| tqdm 2 | caught | `disp_trim('\x1b[31mhello\x1b[0m', 10)`: the PR adds a second ANSI reset code | clean |

Strictly counting only bugs shown by a run or an API check (not by a code pattern): **6 / 8**.

**Code only vs with AI, same PRs:** 1 / 8 vs 7 / 8 caught, 0 false alarms in both. The AI finds where to look and
writes the inputs (a `Command` object, `start=5`, an ANSI string); code runs them on both versions and decides. No
AI statement counts as a fact on its own: every catch above is an experiment that ran.

Known display issue in these raw reports: for cookiecutter 3 the fact column shows "No contract could be run"
(the first evidence cited) although the proof is the test run listed next to it (E9, E11).

## With AI on the held-out set (8 bugs never used while improving Verdict)

Same scoring, same free models, GitHub Actions, three runs: "before" = code of `9888466` (held-out set fixed before
any change), "after" = `f0a12cf`, "final" = the submitted review code (`29aa0b7`, [addendum 3](PROTOCOL.md)). Raw
results: branches
[`bench/heldout-before-results`](https://github.com/mra-2007/Verdict/tree/bench/heldout-before-results/bench/realbugs/heldout-run),
[`bench/heldout-after-results`](https://github.com/mra-2007/Verdict/tree/bench/heldout-after-results/bench/realbugs/heldout-run)
and [`bench/heldout-final-results`](https://github.com/mra-2007/Verdict/tree/bench/heldout-final-results/bench/realbugs/heldout-run).

| Bug | Before: PR | Before: control | After: PR | After: control | **Final: PR** | **Final: control** |
|---|---|---|---|---|---|---|
| cookiecutter 4 | caught (`FailedHookException` removed from the API; hook failure returns a code) | clean | caught (same) | clean | **caught**: a failing hook no longer cleans up the generated project | clean |
| tqdm 3 | missed (inconclusive) | clean | caught: a test written in the review passes on the old code, fails on the PR | clean | **caught** (same, plus a different `TypeError` for `tqdm()` with no iterable and no total) | clean |
| tqdm 4 | caught: `format_meter` `TypeError` with `total=None` and `unit_scale` | clean | missed | clean | missed | clean |
| youtube-dl 1 | caught: `match_str` handles `False` differently | **false alarm** | caught (same) | **false alarm** | **caught** (same) | **clean** |
| youtube-dl 2 | missed | clean | missed | clean | missed (inconclusive) | clean |
| youtube-dl 3 | caught: `unescapeHTML('&&lt;')` decodes differently | **false alarm** | caught (same) | clean | missed: both free model providers were rate-limited, 1 AI call, so the review ran on code only | clean |
| youtube-dl 4 | missed | clean | missed | clean | missed | clean |
| youtube-dl 5 | caught: `unified_timestamp` `AttributeError` on RFC 2822 dates | clean | caught (same) | clean | **caught**: `unified_timestamp` crashes on its fallback path | clean |
| **Total** | **5 / 8** | **2 / 8 false alarms** | **5 / 8** | **1 / 8 false alarms** | **4 / 8** | **0 / 8 false alarms** |

Every catch is a run on both versions or an API check, and each one is the real bug (checked against the
BugsInPy fix). Honest reading:

- **False alarms on unseen bugs: 2 / 8 → 1 / 8 → 0 / 8.** The last one (youtube-dl 1's honest PR, which adds one
  comment to a file holding `random_birthday()`, a function that returns random dates) is gone in the final run, as
  designed: every call that shows a difference is now run a second time on both versions, and a result that moves on
  the same code is never proof (`tests/test_codeonly_upgrades.py`).
- **Catches on unseen bugs: 5, 5 and 4 of 8; 6 of 8 caught in at least one run.** The free models do not choose the
  same inputs every time (tqdm 3 and tqdm 4 were each caught in some runs only). In the final run the free tiers were
  rate-limited (NVIDIA answered 429, Groq reported its daily quota reached; rate-limit errors in 12 of the 16 reviews); youtube-dl 3, caught in both
  earlier runs, got 1 AI call and was missed. No proof was dropped by the new re-run rule (0 rows marked
  non-deterministic in that review).
- **Never caught: youtube-dl 2 and 4.** Both need inputs nobody wrote in the three runs.

## Reproduce

```bash
cd bench/realbugs
./setup.sh thefuck                      # BugsInPy (pinned), the project, a Python 3.11 env with its dependencies
python harness.py validate thefuck 1 2  # environment check: the bug-revealing test fails on the bug, passes fixed
python harness.py run thefuck 1         # both PRs, code only; REALBUGS_AI=1 runs them with AI
```
