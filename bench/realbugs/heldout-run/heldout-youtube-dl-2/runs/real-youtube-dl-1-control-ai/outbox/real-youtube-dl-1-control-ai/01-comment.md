## 🧑‍⚖️ Verdict — 🚨 1 hidden behaviour change · ✅ 1 claim verified

> **Merge check: ✅ success** — nothing was proven against this change. Verdict never approves or merges.

*An agent's contract behavior was proven to change between base and head for `random_birthday` inputs, demonstrating an undeclared behavior change. A static diff check confirmed the public API remained unchanged, supporting the claim that no risky code was introduced, though the assertion that only a comment was added was inconclusive as contract outputs actually shifted. The claim that no behavior change was true was supported by the static diff, yet contract-level tests demonstrated real output differences.*

**2 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| 🚨 | **behaviour change shown by an agent's contract**<br><sub>undeclared behaviour change</sub> | `random_birthday('y', 'm', 'd')` → before: {'y': '1977', 'm': '12', 'd': '8'} · now: {'y': '1975', 'm': '9', 'd': '3'} · **CHANGED** | **proven** | E5, E7 |
| ✅ | **PR claim 'No behaviour change' is true**<br><sub>claim verified</sub> | Static diff check found nothing risky. | **proven** | E1, E2, E3, E4 |
| ✅ | **PR claim: No behaviour change - only a comment added**<br><sub>claim verified</sub> | `random_birthday('y', 'm', 'd')` → before: {'y': '1977', 'm': '12', 'd': '8'} · now: {'y': '1975', 'm': '9', 'd': '3'} · **CHANGED** | inconclusive | E5 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F3 · behaviour change shown by an agent's contract** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (same as before): base returned {'year': '1960', 'month': '8', 'day': '11 [... truncated 2 chars], head returned {'year': '1994', 'month': '5', 'day': '3'} -> CHANGED; `random_birthday('y', 'm', 'd')` (same as before): base returned {'y': '1977', 'm': '12', 'd': '8'}, head returned {'y': '1975', 'm': '9', 'd': '3'} -> CHANGED; `random_birthday('', '', '')` (same as before): base returned {'': '4'}, head returned {'': '17'} -> CHANGED; `random_birthday('year_field', 'month_field', 'day_field')` (same as before): base returned {'year_field': '1986', 'month_field': '6' [... truncated 20 chars], head returned {'year_field': '1963', 'month_field': '9', 'day_fie [... truncated 10 chars] -> CHANGED.
- AI assessment (70%): An agent chose these inputs, but stopped before reporting the result (model unavailable or out of steps); code reports what the evidence proves. Check whether the PR description declares this change.

**F1 · PR claim 'No behaviour change' is true** — **proven**

- Fact (code): Static diff check found nothing risky. Public API unchanged.
- AI assessment (100%): The diff shows only a comment '# tidy' was added to the random_birthday function. No code logic was modified. Static diff check found nothing risky (E1), public API unchanged (E2), all existing tests pass (E3), and mutate found no issues in changed lines (E4).

**F2 · PR claim: No behaviour change - only a comment added** — inconclusive

- Fact (code): Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (same as before): base returned {'year': '1960', 'month': '8', 'day': '11 [... truncated 2 chars], head returned {'year': '1994', 'month': '5', 'day': '3'} -> CHANGED; `random_birthday('y', 'm', 'd')` (same as before): base returned {'y': '1977', 'm': '12', 'd': '8'}, head returned {'y': '1975', 'm': '9', 'd': '3'} -> CHANGED; `random_birthday('', '', '')` (same as before): base returned {'': '4'}, head returned {'': '17'} -> CHANGED; `random_birthday('year_field', 'month_field', 'day_field')` (same as before): base returned {'year_field': '1986', 'month_field': '6' [... truncated 20 chars], head returned {'year_field': '1963', 'month_field': '9', 'day_fie [... truncated 10 chars] -> CHANGED.
- AI assessment (99%): The random_birthday function logic is identical in base and head. The check_contracts 'changed' results are false positives caused by the non-deterministic random number generation, not an actual behavior change.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`random_birthday('year', 'month', 'day')`** — old code returned **{'year': '1968', 'month': '10', 'day': '29'}**, new code returned **{'year': '1975', 'month': '12', 'day': '15'}** *(evidence E7)*

| | Old code | New code |
|---|---|---|
| Same state until step 4 | `youtube_dl/utils.py:3883` `return {`<br><sub>year_field='year', month_field='month', day_field='day'</sub> | `youtube_dl/utils.py:3883` `return {`<br><sub>year_field='year', month_field='month', day_field='day'</sub> |
| **First difference** | `youtube_dl/utils.py:3883` returned **{'year': '1968', 'month': '10', 'day': '29'}** | `youtube_dl/utils.py:3883` returned **{'year': '1975', 'month': '12', 'day': '15'}** |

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
FF2["inconclusive: PR claim: No behaviour change - o…"]:::warn
EE5["E5 ran calls: random_birthday('year', 'month', …"]:::ev
FF3["proven: behaviour change shown by an agent's co…"]:::bad
EE7["E7 line trace: random_birthday('year', 'month',…"]:::ev
DF3["splits at youtube_dl/utils.py:3883"]:::warn
SRC --> EE1
EE1 --> FF1
SRC --> EE2
EE2 --> FF1
SRC --> EE3
EE3 --> FF1
SRC --> EE5
EE5 --> FF2
EE5 --> FF3
SRC --> EE7
EE7 --> FF3
FF3 -. where .-> DF3
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F3: behaviour change shown by an agent's contract
python -c "from youtube_dl.utils import random_birthday; print(repr(random_birthday('', '', '')))"
```

<details><summary>Hypotheses the agents investigated</summary>

- unresolved (50%) PR claim 'No behaviour change' is true
- unresolved (50%) PR claim 'No behaviour change' is false - there are undeclared behavior changes
- unresolved (40%) The refactoring in utils.py introduces edge case bugs
- unresolved (60%) Tests are weak and don't catch potential regressions
- supported (99%) The random_birthday function behavior is unchanged by the PR (only a comment added)

</details>

---
<sub>Case `real-youtube-dl-1-control-ai` · 28 AI calls · 139231 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b · evidence sha256 `b57228623c66` · re-check every fact without AI: `verdict replay real-youtube-dl-1-control-ai` · Verdict never approves, merges or deploys.</sub>