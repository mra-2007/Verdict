## 🧑‍⚖️ Verdict — 🚨 1 hidden behaviour change

> **Merge check: ✅ success** — nothing was proven against this change. Verdict never approves or merges.

*An undeclared behaviour change was proven: the function `random_birthday('year', 'month', 'day')` returned different results on base and head. Two claims stating ‘no behaviour change’ were evaluated as inconclusive; the tests ran on base and head did not conclusively confirm or refute the claim.*

**1 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| 🚨 | **behaviour change shown by an agent's contract**<br><sub>undeclared behaviour change</sub> | Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (same as before): base returned {'year': '1993', 'month': '10', '… | **proven** | E6, E8 |
| ✅ | **PR claim 'no behaviour change' is true**<br><sub>claim verified</sub> | `random_birthday('', '', '')` → before: {'': '16'} · now: {'': '29'} · **holds** | inconclusive | E5 |
| ✅ | **PR claim: 'No behaviour change' - verified**<br><sub>claim verified</sub> | `random_birthday('', '', '')` → before: {'': '16'} · now: {'': '29'} · **holds** | inconclusive | E5, E6 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F3 · behaviour change shown by an agent's contract** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (same as before): base returned {'year': '1993', 'month': '10', 'day': '2 [... truncated 3 chars], head returned {'year': '1972', 'month': '12', 'day': '22'} -> CHANGED.
- AI assessment (70%): An agent chose these inputs, but stopped before reporting the result (model unavailable or out of steps); code reports what the evidence proves. Check whether the PR description declares this change.

**F1 · PR claim 'no behaviour change' is true** — inconclusive

- Fact (code): Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (must not raise): base returned {'year': '1987', 'month': '6', 'day': '24 [... truncated 2 chars], head returned {'year': '1959', 'month': '4', 'day': '15'} -> holds; `random_birthday('', '', '')` (must not raise): base returned {'': '16'}, head returned {'': '29'} -> holds; `random_birthday('y', 'm', 'd')` (must not raise): base returned {'y': '1958', 'm': '11', 'd': '1'}, head returned {'y': '1963', 'm': '5', 'd': '13'} -> holds; `random_birthday('year', 'year', 'year')` (must not raise): base returned {'year': '17'}, head returned {'year': '3'} -> holds (+2 more, 0 changed/broken in total).
- AI assessment (99%): The diff shows only a comment '# tidy' was added at the end of the file. This is a trivial no-op change with zero behavioral impact.

**F2 · PR claim: 'No behaviour change' - verified** — inconclusive

- Fact (code): Contracts run by code on base and head (written by an agent): `random_birthday('year', 'month', 'day')` (must not raise): base returned {'year': '1987', 'month': '6', 'day': '24 [... truncated 2 chars], head returned {'year': '1959', 'month': '4', 'day': '15'} -> holds; `random_birthday('', '', '')` (must not raise): base returned {'': '16'}, head returned {'': '29'} -> holds; `random_birthday('y', 'm', 'd')` (must not raise): base returned {'y': '1958', 'm': '11', 'd': '1'}, head returned {'y': '1963', 'm': '5', 'd': '13'} -> holds; `random_birthday('year', 'year', 'year')` (must not raise): base returned {'year': '17'}, head returned {'year': '3'} -> holds (+2 more, 0 changed/broken in total). Contracts run by code on base and head (written by an agent): `random_birthday(None, None, None)` (must not raise): base returned {None: '23'}, head returned {None: '27'} -> holds.
- AI assessment (95%): The diff shows only a comment '# tidy' was added. The random_birthday function behavior is identical on base and head for all tested edge cases (empty strings, None, unicode, duplicate keys, integers). The 'changed: true' in check_contracts is expected due to random.randint producing different values each run.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`random_birthday('year', 'month', 'day')`** — old code returned **{'year': '1951', 'month': '7', 'day': '31'}**, new code returned **{'year': '1986', 'month': '8', 'day': '11'}** *(evidence E8)*

| | Old code | New code |
|---|---|---|
| Same state until step 4 | `youtube_dl/utils.py:3883` `return {`<br><sub>year_field='year', month_field='month', day_field='day'</sub> | `youtube_dl/utils.py:3883` `return {`<br><sub>year_field='year', month_field='month', day_field='day'</sub> |
| **First difference** | `youtube_dl/utils.py:3883` returned **{'year': '1951', 'month': '7', 'day': '31'}** | `youtube_dl/utils.py:3883` returned **{'year': '1986', 'month': '8', 'day': '11'}** |

<details><summary>🕸️ Proof graph: what was checked, by which experiment, and the verdict</summary>

```mermaid
flowchart LR
classDef bad fill:#fdecea,stroke:#d93025,color:#202124
classDef good fill:#e6f4ea,stroke:#188038,color:#202124
classDef ev fill:#e8f0fe,stroke:#1a73e8,color:#202124
classDef src fill:#f1f3f4,stroke:#5f6368,color:#202124
classDef warn fill:#fef7e0,stroke:#e37400,color:#202124
SRC["the change"]:::src
FF1["inconclusive: PR claim 'no behaviour change' is…"]:::warn
EE5["E5 ran calls: random_birthday('year', 'month', …"]:::ev
FF2["inconclusive: PR claim: 'No behaviour change' -…"]:::warn
EE6["E6 ran calls: random_birthday(None, None, None)…"]:::ev
FF3["proven: behaviour change shown by an agent's co…"]:::bad
EE8["E8 line trace: random_birthday('year', 'month',…"]:::ev
DF3["splits at youtube_dl/utils.py:3883"]:::warn
SRC --> EE5
EE5 --> FF1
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

- unresolved (30%) PR claim 'no behaviour change' is true
- unresolved (70%) PR claim 'no behaviour change' is false - there are undeclared behaviour changes
- supported (90%) The random_birthday function behavior is unchanged by the PR (only a comment added)
- unresolved (50%) The random_birthday function may have edge cases around year/month/day field handling

</details>

---
<sub>Case `real-youtube-dl-1-control-ai` · 17 AI calls · 67029 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, openai/gpt-oss-20b · evidence sha256 `9ea6367062e7` · re-check every fact without AI: `verdict replay real-youtube-dl-1-control-ai` · Verdict never approves, merges or deploys.</sub>