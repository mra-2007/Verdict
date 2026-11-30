## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 1 hidden behaviour change

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

*The PR claim of 'No behaviour change' is false, as `tenumerate([1,2,3], start=5)` and `tenumerate([1,2,3], start=10)` both changed behavior, with the head version raising TypeError while the base returned an enumerate object. This undeclared behavior change represents a regression in the `start` parameter handling between base and head versions, as confirmed by contract verification.*

**2 of 2 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false**<br><sub>claim false</sub> | `tenumerate([1,2,3], start=5)` → before: <enumerate object at 0x7ff5e235a8e0> · now: raised TypeError · **CHANGED** | **proven** | E5 |
| 🚨 | **tenumerate() start parameter behavior changed**<br><sub>undeclared behaviour change</sub> | `tenumerate([1,2,3], start=5)` → before: <enumerate object at 0x7ff5e235a8e0> · now: raised TypeError · **CHANGED** | **proven** | E5, E9, E8, E7 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false** — **proven**

- Fact (code): Contracts run by code on base and head: `tenumerate([1,2,3], start=5)` (same as before): base returned <enumerate object at 0x7ff5e235a8e0>, head raised TypeError -> CHANGED; `tenumerate([1,2,3], start=10)` (same as before): base returned <enumerate object at 0x7ff5d3b88810>, head raised TypeError -> CHANGED. The PR says its behaviour does not change, yet `tenumerate([1,2,3], start=5)` gives a different result on its code.
- AI assessment (95%): The refactor changes tenumerate() behavior: start parameter is passed to tqdm_class as 'total' instead of to enumerate(), causing TypeError for start!=0 and changing enumeration start index to always 0.

**F2 · tenumerate() start parameter behavior changed** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `tenumerate([1,2,3], start=5)` (same as before): base returned <enumerate object at 0x7ff5e235a8e0>, head raised TypeError -> CHANGED; `tenumerate([1,2,3], start=10)` (same as before): base returned <enumerate object at 0x7ff5d3b88810>, head raised TypeError -> CHANGED.
- AI assessment (95%): tenumerate([1,2,3], start=5) and start=10 now raise TypeError on head but worked on base. The start parameter no longer controls enumeration start index.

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
FF1["proven: PR claim 'No behaviour change' is false"]:::bad
EE5["E5 ran calls: tenumerate([1,2,3], start=5) +2"]:::ev
FF2["proven: tenumerate() start parameter behavior c…"]:::bad
EE9["E9 ran calls: tenumerate([1, 2, 3], start=5) +5"]:::ev
EE8["E8 ran calls: tenumerate([1, 2, 3], start=5) +6"]:::ev
SRC --> EE5
EE5 --> FF1
EE5 --> FF2
SRC --> EE9
EE9 --> FF2
SRC --> EE8
EE8 --> FF2
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F1: PR claim 'No behaviour change' is false
python -c "from tqdm.contrib import tenumerate; print(repr(tenumerate([1,2,3], start=5)))"
# F2: tenumerate() start parameter behavior changed
python -c "from tqdm.contrib import tenumerate; print(repr(tenumerate([], start=5)))"
```

<details><summary>Hypotheses the agents investigated</summary>

- rejected (5%) PR claim 'No behaviour change' is true
- supported (95%) The refactor in tqdm/contrib/__init__.py introduces an undeclared behaviour change
- supported (90%) The change in tenumerate passes 'start' to tqdm_class instead of enumerate, breaking the function

</details>

---
<sub>Case `real-tqdm-1-regression-ai` · 30 AI calls · 145204 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, nvidia_nim/minimaxai/minimax-m3.1-flash, openai/gpt-oss-120b · evidence sha256 `51867f2b1eb4` · re-check every fact without AI: `verdict replay real-tqdm-1-regression-ai` · Verdict never approves, merges or deploys.</sub>