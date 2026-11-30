## 🧑‍⚖️ Verdict — 🚨 1 hidden behaviour change

> **Merge check: ✅ success** — nothing was proven against this change. Verdict never approves or merges.

*The `format_meter` function crashes with a `TypeError` when `total=None` and `unit_scale` is used, confirmed by stable failures across 3 runs. No tests cover the `format_meter` function, and none of the planted bugs in the changed lines were caught by the test suite, though two probes showed stable pass/pass results. Additionally, the PR claim of 'No behaviour change' could not be verified, as no automated check exists for this assertion.*

**1 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| 🚨 | **format_meter crashes with TypeError when total=None and unit_scale is used**<br><sub>undeclared behaviour change</sub> | `probe P3` result on base vs head: pass -> fail (3 run(s), stable). | **proven** | E11 |
| ⚠️ | **No tests cover format_meter function**<br><sub>weak tests</sub> | None of 0 planted bugs in the changed lines were caught by the tests. | inconclusive | E4, E7, E8 |
| ❓ | **PR claim 'No behaviour change'**<br><sub>claim unverifiable</sub> | No automated check exists for this claim. | cannot verify | E1, E2, E3, E4 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F3 · format_meter crashes with TypeError when total=None and unit_scale is used** — **proven**

- Fact (code): `probe P3` result on base vs head: pass -> fail (3 run(s), stable).
- AI assessment (95%): The PR claims 'No behaviour change' but removing the 'if total:' guard before 'total *= unit_scale' causes a TypeError when total is None (which occurs when n > total). On base, the guard prevents the multiplication. On head, it crashes with 'TypeError: unsupported operand type(s) for *=: NoneType and int'.

**F2 · No tests cover format_meter function** — inconclusive

- Fact (code): None of 0 planted bugs in the changed lines were caught by the tests. `probe P1` result on base vs head: pass -> pass (1 run(s), stable). `probe P2` result on base vs head: pass -> pass (1 run(s), stable).
- AI assessment (95%): The mutate baseline (E4) found 0 planted bugs caught by tests, and the code graph shows no tests reach the changed format_meter function. My tests (E7, E8) were the first to exercise this function. The refactor lacks test coverage.

**F1 · PR claim 'No behaviour change'** — cannot verify

- Fact (code): No automated check exists for this claim.
- AI assessment (60%): The refactor changes the condition from `if elapsed` to `if elapsed > 0` which behaves differently for negative elapsed values. However, negative elapsed time should not occur in normal usage. No existing tests cover format_meter, and my comparison tests passed on both versions but couldn't capture output strings for direct comparison. Cannot definitively verify or falsify the claim.

</details>

<details><summary>🕸️ Proof graph: what was checked, by which experiment, and the verdict</summary>

```mermaid
flowchart LR
classDef bad fill:#fdecea,stroke:#d93025,color:#202124
classDef good fill:#e6f4ea,stroke:#188038,color:#202124
classDef ev fill:#e8f0fe,stroke:#1a73e8,color:#202124
classDef src fill:#f1f3f4,stroke:#5f6368,color:#202124
classDef warn fill:#fef7e0,stroke:#e37400,color:#202124
SRC["the change"]:::src
FF1["cannot_verify: PR claim 'No behaviour change'"]:::warn
EE1["E1 diff scan"]:::ev
EE2["E2 API diff"]:::ev
EE3["E3 old tests on new code"]:::ev
FF2["inconclusive: No tests cover format_meter funct…"]:::warn
EE4["E4 planted bugs"]:::ev
EE7["E7 test before/after"]:::ev
EE8["E8 test before/after"]:::ev
FF3["proven: format_meter crashes with TypeError whe…"]:::bad
EE11["E11 test before/after"]:::ev
SRC --> EE1
EE1 --> FF1
SRC --> EE2
EE2 --> FF1
SRC --> EE3
EE3 --> FF1
SRC --> EE4
EE4 --> FF2
SRC --> EE7
EE7 --> FF2
SRC --> EE8
EE8 --> FF2
SRC --> EE11
EE11 --> FF3
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

<details><summary>Hypotheses the agents investigated</summary>

- unresolved (50%) PR claim 'No behaviour change' is true
- unresolved (50%) format_meter has a behavior change that affects progress bar display
- unresolved (50%) The refactor introduces a bug in edge cases (empty values, zero division, etc.)
- supported (95%) Removing 'if total:' guard before 'total *= unit_scale' changes behavior when total is 0, None, or other falsy values

</details>

---
<sub>Case `real-tqdm-4-regression-ai` · 34 AI calls · 165530 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b · evidence sha256 `b64a4d4ac9d6` · re-check every fact without AI: `verdict replay real-tqdm-4-regression-ai` · Verdict never approves, merges or deploys.</sub>