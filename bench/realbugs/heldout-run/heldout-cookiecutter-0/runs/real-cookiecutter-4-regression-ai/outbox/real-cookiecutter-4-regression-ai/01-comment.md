## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 2 hidden behaviour changes

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

**3 of 4 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false - FailedHookException removed from public API**<br><sub>claim false</sub> | Public API removed: cookiecutter.exceptions.FailedHookException. | **proven** | E2 |
| 🚨 | **Hook failure handling changed from exception to return code**<br><sub>undeclared behaviour change</sub> | Public API removed: cookiecutter.exceptions.FailedHookException. | **proven** | E2 |
| 🚨 | **behaviour change shown by an agent's contract**<br><sub>undeclared behaviour change</sub> | `run_hook('pre_gen_project', '/tmp', {'project_name': 'test'})` → before: None · now: 0 · **CHANGED** | **proven** | E7, E6, E5, E11 |
| ⚠️ | **Tests don't cover hook failure scenarios**<br><sub>weak tests</sub> | None of 0 planted bugs in the changed lines were caught by the tests. | cannot verify | E4 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false - FailedHookException removed from public API** — **proven**

- Fact (code): Public API removed: cookiecutter.exceptions.FailedHookException.
- AI assessment (95%): The api_diff evidence (E2) confirms that cookiecutter.exceptions.FailedHookException was removed from the public API. This is a breaking change for any user code that catches this exception.

**F2 · Hook failure handling changed from exception to return code** — **proven**

- Fact (code): Public API removed: cookiecutter.exceptions.FailedHookException.
- AI assessment (90%): The diff shows run_script now returns exit status instead of raising FailedHookException, run_script_with_context returns the result, run_hook returns EXIT_SUCCESS or the script's exit code, and generate_files checks for != EXIT_SUCCESS instead of catching FailedHookException. This changes the control flow for hook failures.

**F4 · behaviour change shown by an agent's contract** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `run_hook('pre_gen_project', '/tmp', {'project_name': 'test'})` (same as before): base returned None, head returned 0 -> CHANGED.
- AI assessment (70%): An agent chose these inputs, but stopped before reporting the result (model unavailable or out of steps); code reports what the evidence proves. Check whether the PR description declares this change.

**F3 · Tests don't cover hook failure scenarios** — cannot verify

- Fact (code): None of 0 planted bugs in the changed lines were caught by the tests.
- AI assessment (85%): The mutate evidence (E4) shows 0 planted bugs in changed lines were caught by tests, indicating the test suite doesn't exercise hook failure paths. The behavior change from exception to return code is not tested.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`run_hook('pre_gen_project', '/tmp', {'project_name': 'test'})`** — old code returned **None**, new code returned **0** *(evidence E11)*

| | Old code | New code |
|---|---|---|
| Same state until step 17 | `cookiecutter/hooks.py:112` `return`<br><sub>hook_name='pre_gen_project', project_dir='/tmp', context={'project_name': 'test'}</sub> | `cookiecutter/hooks.py:108` `return EXIT_SUCCESS`<br><sub>hook_name='pre_gen_project', project_dir='/tmp', context={'project_name': 'test'}</sub> |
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
FF1["proven: PR claim 'No behaviour change' is false…"]:::bad
EE2["E2 API diff"]:::ev
FF2["proven: Hook failure handling changed from exce…"]:::bad
FF3["cannot_verify: Tests don't cover hook failure s…"]:::warn
EE4["E4 planted bugs"]:::ev
FF4["proven: behaviour change shown by an agent's co…"]:::bad
EE7["E7 ran calls: run_script('/bin/false', '/tmp') …"]:::ev
EE6["E6 ran calls: run_hook('pre_gen_project', '/tmp…"]:::ev
EE5["E5 ran calls: run_script('/nonexistent/hook.sh'…"]:::ev
DF4["splits at cookiecutter/hooks.py:108"]:::warn
SRC --> EE2
EE2 --> FF1
EE2 --> FF2
SRC --> EE4
EE4 --> FF3
SRC --> EE7
EE7 --> FF4
SRC --> EE6
EE6 --> FF4
SRC --> EE5
EE5 --> FF4
FF4 -. where .-> DF4
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F4: behaviour change shown by an agent's contract
python -c "from cookiecutter.hooks import run_hook; print(repr(run_hook('nonexistent', '.', {})))"
```

🧪 **Draft PR with verified tests:** 1 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_cookiecutter_4_regression_ai_1.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- unresolved (80%) PR claim 'No behaviour change' is false - FailedHookException removal is a breaking change
- unresolved (70%) Hook execution logic changes in generate.py/hooks.py alter error handling behavior
- unresolved (60%) Tests are weak - mutate found 0 planted bugs caught (E4), suggesting poor coverage of changed logic
- supported (90%) Removing FailedHookException breaks public API for users who catch this exception
- unresolved (80%) Hook failure handling behavior changes from exception to return code
- unresolved (70%) Existing tests don't cover hook failure scenarios (weak tests)
- supported (95%) run_hook return value changed from None to 0 (EXIT_SUCCESS) for missing hooks and successful hooks
- unresolved (80%) generate_files no longer cleans up project_dir on hook failure (previously caught FailedHookException and called rmtree)
- unresolved (85%) Hook script failures now return exit code instead of raising exception - callers may not handle this
- unresolved (70%) Permission errors, missing scripts, or other OS errors in run_script may now propagate differently

</details>

---
<sub>Case `real-cookiecutter-4-regression-ai` · 35 AI calls · 197193 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, nvidia_nim/minimaxai/minimax-m3.1-flash, openai/gpt-oss-120b · evidence sha256 `17eba57f3ce2` · re-check every fact without AI: `verdict replay real-cookiecutter-4-regression-ai` · Verdict never approves, merges or deploys.</sub>