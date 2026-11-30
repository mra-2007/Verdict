## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 2 hidden behaviour changes

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

**3 of 4 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'no behaviour change' is false - FailedHookException removal is a breaking API change**<br><sub>claim false</sub> | Public API removed: cookiecutter.exceptions.FailedHookException. | **proven** | E2 |
| 🚨 | **Hook failure handling changed: exception -> return code, cleanup (rmtree) no longer performed**<br><sub>undeclared behaviour change</sub> | Public API removed: cookiecutter.exceptions.FailedHookException. | **proven** | E2 |
| 🚨 | **behaviour change shown by an agent's contract**<br><sub>undeclared behaviour change</sub> | `run_hook('pre_gen_project', '/tmp', {})` → before: None · now: 0 · **CHANGED** | **proven** | E9, E11, E12 |
| ⚠️ | **Tests don't cover hook failure scenarios - mutation testing caught 0 bugs**<br><sub>weak tests</sub> | None of 0 planted bugs in the changed lines were caught by the tests. | cannot verify | E4 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'no behaviour change' is false - FailedHookException removal is a breaking API change** — **proven**

- Fact (code): Public API removed: cookiecutter.exceptions.FailedHookException.
- AI assessment (95%): The api_diff evidence (E2) confirms that cookiecutter.exceptions.FailedHookException was removed from the public API. This is a breaking change for any downstream code that catches this exception.

**F2 · Hook failure handling changed: exception -> return code, cleanup (rmtree) no longer performed** — **proven**

- Fact (code): Public API removed: cookiecutter.exceptions.FailedHookException.
- AI assessment (90%): The diff shows that generate_files() previously caught FailedHookException and called shutil.rmtree(project_dir, ignore_errors=True) on hook failure. Now it checks return code != EXIT_SUCCESS and returns early without cleanup. This changes the behavior when hooks fail - the project directory is no longer cleaned up.

**F4 · behaviour change shown by an agent's contract** — **proven**

- Fact (code): Contracts run by code on base and head (proposed by the attack council, 3 model(s)): `run_hook('pre_gen_project', '/tmp', {})` (same as before): base returned None, head returned 0 -> CHANGED; `run_hook('post_gen_project', '/tmp', {})` (same as before): base returned None, head returned 0 -> CHANGED; `run_hook('missing_hook', '/tmp', {})` (same as before): base returned None, head returned 0 -> CHANGED; `run_hook('pre_gen_project', '/tmp/empty_project', {})` (same as before): base returned None, head returned 0 -> CHANGED (+2 more, 6 changed/broken in total).
- AI assessment (70%): The attack council (several AI models) chose these inputs; code reports what the evidence proves. Check whether the PR description declares this change.

**F3 · Tests don't cover hook failure scenarios - mutation testing caught 0 bugs** — cannot verify

- Fact (code): None of 0 planted bugs in the changed lines were caught by the tests.
- AI assessment (85%): The mutate evidence (E4) shows 0 planted bugs in changed lines were caught by tests. The test_hooks.py only tests successful hook execution (test_run_script, test_run_script_cwd, test_run_script_with_context, test_run_hook). No tests verify behavior when hooks fail (non-zero exit code).

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`run_hook('pre_gen_project', '/tmp', {})`** — old code returned **None**, new code returned **0** *(evidence E11)*

| | Old code | New code |
|---|---|---|
| Same state until step 17 | `cookiecutter/hooks.py:112` `return`<br><sub>hook_name='pre_gen_project', project_dir='/tmp', context={}</sub> | `cookiecutter/hooks.py:108` `return EXIT_SUCCESS`<br><sub>hook_name='pre_gen_project', project_dir='/tmp', context={}</sub> |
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
FF1["proven: PR claim 'no behaviour change' is false…"]:::bad
EE2["E2 API diff"]:::ev
FF2["proven: Hook failure handling changed: exceptio…"]:::bad
FF3["cannot_verify: Tests don't cover hook failure s…"]:::warn
EE4["E4 planted bugs"]:::ev
FF4["proven: behaviour change shown by an agent's co…"]:::bad
EE9["E9 ran calls: run_script('/nonexistent/hook.sh'…"]:::ev
EE11["E11 line trace: run_hook('pre_gen_project', '/t…"]:::ev
EE12["E12 test before/after"]:::ev
DF4["splits at cookiecutter/hooks.py:108"]:::warn
SRC --> EE2
EE2 --> FF1
EE2 --> FF2
SRC --> EE4
EE4 --> FF3
SRC --> EE9
EE9 --> FF4
SRC --> EE11
EE11 --> FF4
SRC --> EE12
EE12 --> FF4
FF4 -. where .-> DF4
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F4: behaviour change shown by an agent's contract
python -c "from cookiecutter.hooks import run_hook; print(repr(run_hook('missing_hook', '/tmp', {})))"
```

🧪 **Draft PR with verified tests:** 1 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_cookiecutter_4_regression_ai_1.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- unresolved (80%) PR claim 'no behaviour change' is false - FailedHookException removal is a breaking change
- unresolved (70%) Refactor in generate.py, hooks.py, exceptions.py introduces undeclared behavior changes
- unresolved (60%) Tests are weak - mutate found 0 planted bugs caught (but 0 planted suggests no changed lines tested?)
- unresolved (85%) Hook failure handling behavior changed: exception -> return code, and cleanup (rmtree) is no longer performed on hook failure
- unresolved (70%) Existing tests don't catch this because they don't test hook failure scenarios
- supported (90%) generate_files no longer cleans up project_dir on pre_gen_project hook failure (non-zero exit)
- supported (95%) run_hook returns exit code (int) instead of None or raising FailedHookException
- supported (90%) run_script_with_context now returns exit code instead of None
- unresolved (80%) Error messages changed: no more 'Hook script failed (exit status: X)' exception message

</details>

---
<sub>Case `real-cookiecutter-4-regression-ai` · 35 AI calls · 202251 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, nvidia_nim/minimaxai/minimax-m3.1-flash, openai/gpt-oss-120b · evidence sha256 `b614e259a113` · re-check every fact without AI: `verdict replay real-cookiecutter-4-regression-ai` · Verdict never approves, merges or deploys.</sub>