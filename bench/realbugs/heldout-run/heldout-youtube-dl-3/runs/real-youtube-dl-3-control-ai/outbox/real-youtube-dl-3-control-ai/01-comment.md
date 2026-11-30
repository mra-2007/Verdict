## 🧑‍⚖️ Verdict — 🚨 1 hidden behaviour change · ✅ 1 claim verified

> **Merge check: ✅ success** — nothing was proven against this change. Verdict never approves or merges.

*An agent's contract test proved a behaviour change in `random_birthday('year', 'month', 'day')`, where base returned year '1961' and head returned '1953'. The PR claim 'No behaviour change' is proven based on static diff and no existing test failures, but the 'Small cleanup. No behaviour change.' claim is inconclusive due to the contract output shift.*

**2 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| 🚨 | **behaviour change shown by an agent's contract**<br><sub>undeclared behaviour change</sub> | Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (same as before): base returned {'year': '1961', 'month': '5', 'd… | **proven** | E6, E8 |
| ✅ | **PR claim 'No behaviour change' is true**<br><sub>claim verified</sub> | Static diff check found nothing risky. | **proven** | E1, E2, E3, E4 |
| ✅ | **PR claim: 'Small cleanup. No behaviour change.'**<br><sub>claim verified</sub> | `random_birthday('y', 'm', 'd')` → before: {'y': '1959', 'm': '1', 'd': '10'} · now: {'y': '1968', 'm': '12', 'd': '13'} · **holds** | inconclusive | E5, E6 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F3 · behaviour change shown by an agent's contract** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (same as before): base returned {'year': '1961', 'month': '5', 'day': '27 [... truncated 2 chars], head returned {'year': '1953', 'month': '1', 'day': '11'} -> CHANGED.
- AI assessment (70%): An agent chose these inputs, but stopped before reporting the result (model unavailable or out of steps); code reports what the evidence proves. Check whether the PR description declares this change.

**F1 · PR claim 'No behaviour change' is true** — **proven**

- Fact (code): Static diff check found nothing risky. Public API unchanged. 0 existing test(s) from base fail on the new code.
- AI assessment (100%): The diff shows only a trivial cosmetic change (blank line + comment '# tidy') with no functional code modifications. All baseline checks pass.

**F2 · PR claim: 'Small cleanup. No behaviour change.'** — inconclusive

- Fact (code): Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (must not raise): base returned {'year': '1987', 'month': '10', 'day': '9 [... truncated 2 chars], head returned {'year': '1954', 'month': '9', 'day': '15'} -> holds; `random_birthday('y', 'm', 'd')` (must not raise): base returned {'y': '1959', 'm': '1', 'd': '10'}, head returned {'y': '1968', 'm': '12', 'd': '13'} -> holds; `random_birthday('', '', '')` (must not raise): base returned {'': '26'}, head returned {'': '25'} -> holds; `random_birthday('year_field', 'month_field', 'day_field')` (must not raise): base returned {'year_field': '1959', 'month_field': '10 [... truncated 21 chars], head returned {'year_field': '1955', 'month_field': '11', 'day_fi [... truncated 11 chars] -> holds. Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', '…
- AI assessment (95%): The PR claim is verified. The diff shows only a comment '# tidy' was added. The random_birthday function (the last function in the file) produces identical structure and value ranges on both base and head. The 'changed' result in same_as_base check is due to expected non-determinism from random.randint, not a behavior change.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`random_birthday('year', 'month', 'day')`** — old code returned **{'year': '1974', 'month': '3', 'day': '17'}**, new code returned **{'year': '1989', 'month': '12', 'day': '13'}** *(evidence E8)*

| | Old code | New code |
|---|---|---|
| Same state until step 4 | `youtube_dl/utils.py:3822` `return {`<br><sub>year_field='year', month_field='month', day_field='day'</sub> | `youtube_dl/utils.py:3822` `return {`<br><sub>year_field='year', month_field='month', day_field='day'</sub> |
| **First difference** | `youtube_dl/utils.py:3822` returned **{'year': '1974', 'month': '3', 'day': '17'}** | `youtube_dl/utils.py:3822` returned **{'year': '1989', 'month': '12', 'day': '13'}** |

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
FF2["inconclusive: PR claim: 'Small cleanup. No beha…"]:::warn
EE5["E5 ran calls: random_birthday('year', 'month', …"]:::ev
EE6["E6 ran calls: random_birthday('year', 'month', …"]:::ev
FF3["proven: behaviour change shown by an agent's co…"]:::bad
EE8["E8 line trace: random_birthday('year', 'month',…"]:::ev
DF3["splits at youtube_dl/utils.py:3822"]:::warn
SRC --> EE1
EE1 --> FF1
SRC --> EE2
EE2 --> FF1
SRC --> EE3
EE3 --> FF1
SRC --> EE5
EE5 --> FF2
SRC --> EE6
EE6 --> FF2
EE6 --> FF3
SRC --> EE8
EE8 --> FF3
FF3 -. where .-> DF3
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F3: behaviour change shown by an agent's contract
python -c "from youtube_dl.utils import random_birthday; print(repr(random_birthday('year', 'month', 'day')))"
```

<details><summary>Hypotheses the agents investigated</summary>

- supported (100%) PR claim 'No behaviour change' is true
- rejected (0%) PR claim 'No behaviour change' is false - there are undeclared behavior changes
- supported (90%) The PR only adds a comment '# tidy' at the end of youtube_dl/utils.py with no functional behavior change

</details>

---
<sub>Case `real-youtube-dl-3-control-ai` · 20 AI calls · 85358 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b · evidence sha256 `3df8a18c359c` · re-check every fact without AI: `verdict replay real-youtube-dl-3-control-ai` · Verdict never approves, merges or deploys.</sub>