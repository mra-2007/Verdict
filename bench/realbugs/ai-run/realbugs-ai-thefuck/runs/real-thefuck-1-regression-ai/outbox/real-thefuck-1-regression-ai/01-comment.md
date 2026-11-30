## 🧑‍⚖️ Verdict — 🚨 2 hidden behaviour changes

> **Merge check: ✅ success** — nothing was proven against this change. Verdict never approves or merges.

*The most serious finding is that the regex restriction breaks non‑lowercase pip commands, proven by probe P1. Next, the regex change also breaks matching for valid pip command characters (uppercase, numbers, underscores, hyphens), proven by probe P2 (and confirmed by probe P3). The claim that ‘No behaviour change’ is false remains inconclusive, as probe P1 shows a pass‑to‑fail change but the overall claim cannot be fully confirmed.*

**2 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| 🚨 | **Regex restriction breaks non-lowercase pip commands**<br><sub>undeclared behaviour change</sub> | `probe P1` result on base vs head: pass -> fail (3 run(s), stable). | **proven** | E6 |
| 🚨 | **Regex change breaks matching for valid pip command characters (uppercase, numbers, underscores, hyp…**<br><sub>undeclared behaviour change</sub> | `probe P2` result on base vs head: pass -> fail (3 run(s), stable). | **proven** | E9, E10 |
| ❌ | **PR claim 'No behaviour change' is false**<br><sub>claim false</sub> | `probe P1` result on base vs head: pass -> fail (3 run(s), stable). | inconclusive | E6 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F2 · Regex restriction breaks non-lowercase pip commands** — **proven**

- Fact (code): `probe P1` result on base vs head: pass -> fail (3 run(s), stable).
- AI assessment (95%): Commands like 'pip INSTALL', 'pip install-package', 'pip install_package', 'pip install2' are no longer recognized and corrected. The existing test only covers lowercase commands, so this regression was not caught.

**F3 · Regex change breaks matching for valid pip command characters (uppercase, numbers, underscores, hyphens)** — **proven**

- Fact (code): `probe P2` result on base vs head: pass -> fail (3 run(s), stable). `probe P3` result on base vs head: pass -> pass (1 run(s), stable).
- AI assessment (95%): The PR claims 'No behaviour change' but the regex pattern was changed from ([^"]+) to ([a-z]+) in both the broken_cmd and new_cmd extraction. This breaks matching for pip commands containing uppercase letters, numbers, underscores, or hyphens - all valid characters in pip command names. The base version correctly handles these cases, but the head version fails with IndexError because the regex no…

**F1 · PR claim 'No behaviour change' is false** — inconclusive

- Fact (code): `probe P1` result on base vs head: pass -> fail (3 run(s), stable).
- AI assessment (95%): The regex change from [^"]+ to [a-z]+ restricts matched commands to lowercase letters only, breaking uppercase, hyphenated, underscored, and numeric command names.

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
FF1["inconclusive: PR claim 'No behaviour change' is…"]:::warn
EE6["E6 test before/after"]:::ev
FF2["proven: Regex restriction breaks non-lowercase …"]:::bad
FF3["proven: Regex change breaks matching for valid …"]:::bad
EE9["E9 test before/after"]:::ev
EE10["E10 test before/after"]:::ev
SRC --> EE6
EE6 --> FF1
EE6 --> FF2
SRC --> EE9
EE9 --> FF3
SRC --> EE10
EE10 --> FF3
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

<details><summary>Hypotheses the agents investigated</summary>

- rejected (5%) PR claim 'No behaviour change' is true
- supported (95%) The refactoring in pip_unknown_command.py introduces an undeclared behavior change
- supported (90%) The regex change from ([^"]+) to ([a-z]+) breaks matching for pip commands containing uppercase letters, numbers, underscores, or hyphens

</details>

---
<sub>Case `real-thefuck-1-regression-ai` · 29 AI calls · 126258 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, nvidia_nim/minimaxai/minimax-m3.1-flash, openai/gpt-oss-120b, openai/gpt-oss-20b · evidence sha256 `5d2587d678b6` · re-check every fact without AI: `verdict replay real-thefuck-1-regression-ai` · Verdict never approves, merges or deploys.</sub>