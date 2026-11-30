## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 1 hidden behaviour change

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

*The PR claim of 'No behaviour change' is proven false: contract tests show `match_str('!x', {'x': False})` changed from True to False and `match_str('x', {'x': False})` changed from False to True between base and head, indicating a behavioral change in boolean value handling within `match_str`/`_match_one`. Additionally, the test suite has gaps as it does not fully cover boolean values with unary operators, leaving some changes undetected.*

**2 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false**<br><sub>claim false</sub> | `match_str('!x', {'x': False})` → before: True · now: False · **CHANGED** | **proven** | E6, E11, E12 |
| 🚨 | **Boolean value handling changed in match_str/_match_one**<br><sub>undeclared behaviour change</sub> | `match_str('!x', {'x': False})` → before: True · now: False · **CHANGED** | **proven** | E6, E9, E11 |
| ⚠️ | **Tests don't cover boolean values with unary operators**<br><sub>weak tests</sub> | `match_str('!x', {'x': False})` → before: True · now: False · **CHANGED** | inconclusive | E4, E6 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false** — **proven**

- Fact (code): Contracts run by code on base and head: `match_str('!x', {'x': False})` (same as before): base returned True, head returned False -> CHANGED; `match_str('x', {'x': False})` (same as before): base returned False, head returned True -> CHANGED. The PR says its behaviour does not change, yet `match_str('!x', {'x': False})` gives a different result on its code.
- AI assessment (95%): The refactor changes behavior for boolean values. The original code explicitly handled booleans with isinstance(v, bool) check, returning the boolean value directly. The new code treats booleans like other values (truthy/falsy), causing different results for False values.

**F2 · Boolean value handling changed in match_str/_match_one** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `match_str('!x', {'x': False})` (same as before): base returned True, head returned False -> CHANGED; `match_str('x', {'x': False})` (same as before): base returned False, head returned True -> CHANGED.
- AI assessment (95%): The refactor removes special boolean handling. Base: match_str('!x', {'x': False}) -> True, match_str('x', {'x': False}) -> False. Head: match_str('!x', {'x': False}) -> False, match_str('x', {'x': False}) -> True. This affects filtering with boolean fields.

**F3 · Tests don't cover boolean values with unary operators** — inconclusive

- Fact (code): Contracts run by code on base and head (written by an agent): `match_str('!x', {'x': False})` (same as before): base returned True, head returned False -> CHANGED; `match_str('x', {'x': False})` (same as before): base returned False, head returned True -> CHANGED; `match_str('', {'x': True})` (same as before): base raised ValueError, head raised ValueError -> same; `match_str('', {'x': False})` (same as before): base raised ValueError, head raised ValueError -> same (+2 more, 2 changed/broken in total).
- AI assessment (85%): The existing test_match_str tests don't include cases with boolean values (True/False) combined with unary operators (!x, x). This allowed the behavior change to go undetected. The mutate baseline (E4) also found 0 planted bugs caught, confirming weak test coverage for this function.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`match_str('!x', {'x': False})`** — old code returned **True**, new code returned **False** *(evidence E11)*

| | Old code | New code |
|---|---|---|
| Same state until step 29 | `youtube_dl/utils.py:2578` `'!': lambda v: (v is False) if isinstance(v, bool) else (v is None),`<br><sub>v=False</sub> | `youtube_dl/utils.py:2578` `'!': lambda v: v is None,`<br><sub>v=False</sub> |
| **First difference** | `youtube_dl/utils.py:2578` returned **True** | `youtube_dl/utils.py:2578` returned **False** |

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
EE6["E6 ran calls: match_str('', 'x': True) +5"]:::ev
EE11["E11 line trace: match_str('!x', 'x': False)"]:::ev
EE12["E12 test before/after"]:::ev
DF1["splits at youtube_dl/utils.py:2578"]:::warn
FF2["proven: Boolean value handling changed in match…"]:::bad
EE9["E9 ran calls: match_str('x', 'x': False) +7"]:::ev
DF2["splits at youtube_dl/utils.py:2578"]:::warn
FF3["inconclusive: Tests don't cover boolean values …"]:::warn
EE4["E4 planted bugs"]:::ev
SRC --> EE6
EE6 --> FF1
SRC --> EE11
EE11 --> FF1
SRC --> EE12
EE12 --> FF1
FF1 -. where .-> DF1
EE6 --> FF2
SRC --> EE9
EE9 --> FF2
EE11 --> FF2
FF2 -. where .-> DF2
SRC --> EE4
EE4 --> FF3
EE6 --> FF3
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F1: PR claim 'No behaviour change' is false
python -c "from youtube_dl.utils import match_str; print(repr(match_str('x', {'x': False})))"
```

🧪 **Draft PR with verified tests:** 1 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_youtube_dl_1_regression_ai_1.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- rejected (5%) PR claim 'No behaviour change' is true
- rejected (10%) PR claim 'Small cleanup' is accurate
- supported (95%) The refactor in _match_one function changes behavior
- supported (90%) The change in UNARY_OPERATORS alters behavior for boolean False: old code returns False for '' operator on False, new code returns True

</details>

---
<sub>Case `real-youtube-dl-1-regression-ai` · 30 AI calls · 166279 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b · evidence sha256 `f0508513008b` · re-check every fact without AI: `verdict replay real-youtube-dl-1-regression-ai` · Verdict never approves, merges or deploys.</sub>