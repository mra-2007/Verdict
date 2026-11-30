## 🧑‍⚖️ Verdict — ✅ 1 claim verified

> **Merge check: ✅ success** — nothing was proven against this change. Verdict never approves or merges.

*The PR claim 'No behaviour change' is proven true. A static diff check found nothing risky, and the public API remained unchanged. No existing base tests fail on the new code, and the one other failing test also fails on the old code, so it is not counted.*

**1 of 1 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ✅ | **PR claim 'No behaviour change' is true**<br><sub>claim verified</sub> | Static diff check found nothing risky. | **proven** | E1, E2, E3 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is true** — **proven**

- Fact (code): Static diff check found nothing risky. Public API unchanged. 0 existing test(s) from base fail on the new code. 1 other failing test(s) also fail on the old code, so they are not counted: ::tests.shells.
- AI assessment (100%): The diff shows only a blank line and comment '# tidy' added at end of file - purely cosmetic with no functional change. Static diff check found nothing risky (E1), public API unchanged (E2), all existing tests pass on new code (E3).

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
FF1["proven: PR claim 'No behaviour change' is true"]:::bad
EE1["E1 diff scan"]:::ev
EE2["E2 API diff"]:::ev
EE3["E3 old tests on new code"]:::ev
SRC --> EE1
EE1 --> FF1
SRC --> EE2
EE2 --> FF1
SRC --> EE3
EE3 --> FF1
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

<details><summary>Hypotheses the agents investigated</summary>

- supported (100%) The PR claim 'No behaviour change' is true - the refactoring only simplifies code without changing functionality
- rejected (0%) The refactoring introduces undeclared behaviour changes in thefuck/utils.py
- supported (100%) The format_raw_script function behavior is unchanged by the PR (only a comment added)

</details>

---
<sub>Case `real-thefuck-2-control-ai` · 22 AI calls · 91979 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b · evidence sha256 `395ee95cfb50` · re-check every fact without AI: `verdict replay real-thefuck-2-control-ai` · Verdict never approves, merges or deploys.</sub>