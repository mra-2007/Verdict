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

## With AI

Not run yet. The same 16 PRs with AI run on GitHub Actions (`.github/workflows/realbugs-ai.yml`) once a model key
is added; the results will be added here unchanged, whatever they are.

## Reproduce

```bash
cd bench/realbugs
./setup.sh thefuck                      # BugsInPy (pinned), the project, a Python 3.11 env with its dependencies
python harness.py validate thefuck 1 2  # environment check: the bug-revealing test fails on the bug, passes fixed
python harness.py run thefuck 1         # both PRs, code only; REALBUGS_AI=1 runs them with AI
```
