## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 2 hidden behaviour changes

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

*Proven undeclared behavior changes show that hook failures no longer clean up generated project directories, and hooks (pre_gen_project, post_gen_project, unknown_hook) that previously returned None now return 0. A public API removal (cookiecutter.exceptions.FailedHookException) was introduced, though dependency break status remains inconclusive. Test coverage is inconclusive: 0 base tests fail on the new code, but 12 pre-existing failures unrelated to the change were noted.*

**3 of 5 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **No behaviour change claim is false**<br><sub>claim false</sub> | Public API removed: cookiecutter.exceptions.FailedHookException. | **proven** | E2 |
| 🚨 | **Hook failure no longer cleans up generated project directory**<br><sub>undeclared behaviour change</sub> | Public API removed: cookiecutter.exceptions.FailedHookException. | **proven** | E2 |
| 🚨 | **behaviour change shown by an agent's contract**<br><sub>undeclared behaviour change</sub> | `run_hook('pre_gen_project', '/nonexistent/project', {})` → before: None · now: 0 · **CHANGED** | **proven** | E10, E9, E13, E14 |
| ⚠️ | **Tests don't catch removed exception or missing cleanup behavior**<br><sub>weak tests</sub> | 0 existing test(s) from base fail on the new code. | inconclusive | E3, E4 |
| 📦 | **Public API removal**<br><sub>dependency break</sub> | Public API removed: cookiecutter.exceptions.FailedHookException. | inconclusive | E2 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · No behaviour change claim is false** — **proven**

- Fact (code): Public API removed: cookiecutter.exceptions.FailedHookException.
- AI assessment (95%): Removal of FailedHookException and change from exception to return code constitute a breaking API change and altered runtime behaviour.

**F3 · Hook failure no longer cleans up generated project directory** — **proven**

- Fact (code): Public API removed: cookiecutter.exceptions.FailedHookException.
- AI assessment (90%): In base generate.py lines 260-267, pre_gen_project hook failure caught FailedHookException and called shutil.rmtree(project_dir) for cleanup. In head version, hook failure returns early WITHOUT cleanup. Same for post_gen_project. This leaves generated directories on disk after hook failures.

**F5 · behaviour change shown by an agent's contract** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `run_hook('pre_gen_project', '/nonexistent/project', {})` (same as before): base returned None, head returned 0 -> CHANGED; `run_hook('post_gen_project', '/nonexistent/project', {})` (same as before): base returned None, head returned 0 -> CHANGED; `run_hook('unknown_hook', '/nonexistent/project', {})` (same as before): base returned None, head returned 0 -> CHANGED.
- AI assessment (70%): An agent chose these inputs, but stopped before reporting the result (model unavailable or out of steps); code reports what the evidence proves. Check whether the PR description declares this change.

**F4 · Tests don't catch removed exception or missing cleanup behavior** — inconclusive

- Fact (code): 0 existing test(s) from base fail on the new code. 12 other failing test(s) also fail on the old code, so they are not counted: ::tests.replay.test_replay, ::tests.test_abbreviation_expansion, ::tests.test_cli.
- AI assessment (80%): E3 shows 0 base tests fail on new code (but 12 pre-existing failures). E4 shows 0 planted bugs caught. The test suite doesn't verify cleanup behavior on hook failure or the exception API.

**F2 · Public API removal** — inconclusive

- Fact (code): Public API removed: cookiecutter.exceptions.FailedHookException.
- AI assessment (90%): FailedHookException was part of the public API and is removed, breaking downstream code that may import it.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`run_hook('pre_gen_project', '/nonexistent/project', {})`** — old code returned **None**, new code returned **0** *(evidence E13)*

| | Old code | New code |
|---|---|---|
| Same state until step 17 | `cookiecutter/hooks.py:112` `return`<br><sub>hook_name='pre_gen_project', project_dir='/nonexistent/project', context={}</sub> | `cookiecutter/hooks.py:108` `return EXIT_SUCCESS`<br><sub>hook_name='pre_gen_project', project_dir='/nonexistent/project', context={}</sub> |
| **First difference** | `cookiecutter/hooks.py:112` returned **None** | `cookiecutter/hooks.py:108` returned **0** |

<details><summary>🕸️ Proof graph: what was checked, by which experiment, and the verdict</summary>

```mermaid
flowchart LR
classDef bad fill:#fdecea,stroke:#d93025,color:#202124
classDef good fill:#e6f4ea,stroke:#188038,color:#202124
classDef ev fill:#e8f0fe,stroke:#1a73e8,color:#202124
classDef src fill:#f1f3f4,stroke:#5f6368,color:#202124
classDef warn fill:#fef7e0,stroke:#e37400,color:#202124
SRC["the change"]:::src
FF1["proven: No behaviour change claim is false"]:::bad
EE2["E2 API diff"]:::ev
FF2["inconclusive: Public API removal"]:::warn
FF3["proven: Hook failure no longer cleans up genera…"]:::bad
FF4["inconclusive: Tests don't catch removed excepti…"]:::warn
EE3["E3 old tests on new code"]:::ev
EE4["E4 planted bugs"]:::ev
FF5["proven: behaviour change shown by an agent's co…"]:::bad
EE10["E10 ran calls: run_hook('pre_gen_project', '/no…"]:::ev
EE9["E9 ran calls: run_script('/nonexistent/hook.sh'…"]:::ev
EE13["E13 line trace: run_hook('pre_gen_project', '/n…"]:::ev
DF5["splits at cookiecutter/hooks.py:108"]:::warn
SRC --> EE2
EE2 --> FF1
EE2 --> FF2
EE2 --> FF3
SRC --> EE3
EE3 --> FF4
SRC --> EE4
EE4 --> FF4
SRC --> EE10
EE10 --> FF5
SRC --> EE9
EE9 --> FF5
SRC --> EE13
EE13 --> FF5
FF5 -. where .-> DF5
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F5: behaviour change shown by an agent's contract
python -c "from cookiecutter.hooks import run_hook; print(repr(run_hook('nonexistent_hook', '/tmp', {})))"
```

🧪 **Draft PR with verified tests:** 1 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_cookiecutter_4_regression_ai_1.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- supported (90%) Claim 'No behaviour change' is false - FailedHookException removal is a breaking change
- unresolved (70%) The refactoring in generate.py, hooks.py, exceptions.py introduces other undeclared behavior changes
- unresolved (60%) Tests are weak - they don't catch the removed exception or other behavior changes
- unresolved (80%) PR claim 'No behaviour change' is false - FailedHookException removal is a breaking API change
- unresolved (70%) The exception-to-return-code refactoring changes error handling behavior for hook failures
- unresolved (60%) Existing tests may not cover the hook failure path, making the change appear safe
- supported (90%) run_hook return value changed from None to EXIT_SUCCESS (0) when no hook found
- supported (90%) run_hook return value changed from None to exit code when hook runs
- supported (90%) generate_files error handling changed from exception to return code check
- unresolved (70%) FailedHookException no longer raised - may break callers that catch it
- unresolved (80%) run_script_with_context now returns exit code instead of None
- unresolved (80%) run_script now returns exit code instead of raising on failure

</details>

---
<sub>Case `real-cookiecutter-4-regression-ai` · 33 AI calls · 174553 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, openai/gpt-oss-120b, nvidia_nim/minimaxai/minimax-m3.1-flash · evidence sha256 `257c2b8617c7` · re-check every fact without AI: `verdict replay real-cookiecutter-4-regression-ai` · Verdict never approves, merges or deploys.</sub>