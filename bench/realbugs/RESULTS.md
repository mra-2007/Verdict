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

## Reproduce

```bash
cd bench/realbugs
./setup.sh thefuck                      # BugsInPy (pinned), the project, a Python 3.11 env with its dependencies
python harness.py validate thefuck 1 2  # environment check: the bug-revealing test fails on the bug, passes fixed
python harness.py run thefuck 1         # both PRs, code only; REALBUGS_AI=1 runs them with AI
```
