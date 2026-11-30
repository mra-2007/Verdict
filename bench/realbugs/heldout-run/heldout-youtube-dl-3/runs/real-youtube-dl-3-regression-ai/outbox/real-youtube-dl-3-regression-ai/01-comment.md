## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 3 hidden behaviour changes

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

*The PR claim 'No behaviour change' is proven false: `unescapeHTML('&&amp;')` changed output from `&&` to `&&amp;`. Multiple undeclared behaviour changes were confirmed, showing `unescapeHTML` breaks on consecutive `&` characters due to regex alterations, though the existing test `test_unescape_html` passed and did not catch the regression.*

**4 of 5 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false**<br><sub>claim false</sub> | `unescapeHTML('&&amp;')` → before: '&&' · now: '&&amp;' · **CHANGED** | **proven** | E10, E19, E20 |
| 🚨 | **unescapeHTML fails to decode &amp; after another &**<br><sub>undeclared behaviour change</sub> | `unescapeHTML('&&amp;')` → before: '&&' · now: '&&amp;' · **CHANGED** | **proven** | E10, E19 |
| 🚨 | **unescapeHTML breaks on consecutive '&' characters - regex change alters entity parsing**<br><sub>undeclared behaviour change</sub> | `unescapeHTML('&&amp;')` → before: '&&' · now: '&&amp;' · **CHANGED** | **proven** | E11, E17, E19 |
| 🚨 | **behaviour change shown by an agent's contract**<br><sub>undeclared behaviour change</sub> | `unescapeHTML('&&amp;')` → before: '&&' · now: '&&amp;' · **CHANGED** | **proven** | E12, E19, E21 |
| ⚠️ | **Existing test_unescape_html doesn't catch the regression**<br><sub>weak tests</sub> | `unescapeHTML('&&amp;')` → before: '&&' · now: '&&amp;' · **CHANGED** | inconclusive | E9, E10 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false** — **proven**

- Fact (code): Contracts run by code on base and head: `unescapeHTML('&&amp;')` (same as before): base returned '&&', head returned '&&amp;' -> CHANGED. The PR says its behaviour does not change, yet `unescapeHTML('&&amp;')` gives a different result on its code.
- AI assessment (95%): The unescapeHTML function behavior changed: unescapeHTML('&&amp;') returns '&&amp;' on head but '&&' on base.

**F2 · unescapeHTML fails to decode &amp; after another &** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `unescapeHTML('&&amp;')` (same as before): base returned '&&', head returned '&&amp;' -> CHANGED.
- AI assessment (95%): The simplified regex pattern '&(#?)(x?)(\w{1,8});' requires a semicolon immediately after the entity name, but the original pattern '&(#?)(x?)(\w{1,8});' with the while loop would repeatedly apply substitutions, catching entities that appear after other characters. The new single-pass re.sub misses '&amp;' in '&&amp;'.

**F4 · unescapeHTML breaks on consecutive '&' characters - regex change alters entity parsing** — **proven**

- Fact (code): Contracts run by code on base and head (proposed by the attack council, 3 model(s)): `unescapeHTML('&&amp;')` (same as before): base returned '&&', head returned '&&amp;' -> CHANGED. Contracts run by code on base and head (written by an agent): `unescapeHTML('&&&amp;&amp;')` (same as before): base returned '&&&&', head returned '&&&amp;&' -> CHANGED; `unescapeHTML('&&amp;&amp;')` (same as before): base returned '&&&', head returned '&&amp;&' -> CHANGED; `unescapeHTML('&&amp;lt;')` (same as before): base returned '&&lt;', head returned '&&amp;lt;' -> CHANGED; `unescapeHTML('&&amp;amp;')` (same as before): base returned '&&amp;', head returned '&&amp;amp;' -> CHANGED.
- AI assessment (95%): The regex change from r'&([^&;]+;)' to r'&([^;]+;)' in unescapeHTML allows '&' to be part of entity names. This breaks parsing of consecutive '&' characters: old regex treats each '&' as a potential entity start (since '&' is excluded from entity names), new regex greedily matches from first '&' to next ';'. PR claims 'No behaviour change' but 5 proven behavior changes exist: unescapeHTML('&&amp;…

**F5 · behaviour change shown by an agent's contract** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `unescapeHTML('&&amp;')` (same as before): base returned '&&', head returned '&&amp;' -> CHANGED; `unescapeHTML('&&&amp;')` (same as before): base returned '&&&', head returned '&&&amp;' -> CHANGED; `unescapeHTML('&&lt;')` (same as before): base returned '&<', head returned '&&lt;' -> CHANGED.
- AI assessment (70%): An agent chose these inputs, but stopped before reporting the result (model unavailable or out of steps); code reports what the evidence proves. Check whether the PR description declares this change.

**F3 · Existing test_unescape_html doesn't catch the regression** — inconclusive

- Fact (code): `test/test_utils.py::TestUtil::test_unescape_html` passed 1/1 runs on f983f20. Contracts run by code on base and head (written by an agent): `unescapeHTML('&&amp;')` (same as before): base returned '&&', head returned '&&amp;' -> CHANGED.
- AI assessment (90%): The test test_unescape_html passes on head (E9) but doesn't test the case of consecutive entities like '&&amp;' which now fails (E10).

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`unescapeHTML('&&amp;')`** — old code returned **'&&'**, new code returned **'&&amp;'** *(evidence E19)*

| | Old code | New code |
|---|---|---|
| Same state until step 5 | `youtube_dl/utils.py:598` `return re.sub(`<br><sub>s='&&amp;'</sub> | `youtube_dl/utils.py:598` `return re.sub(`<br><sub>s='&&amp;'</sub> |
| **First difference** | `youtube_dl/utils.py:599` `r'&([^&;]+;)', lambda m: _htmlentity_transform(m.group(1)), s)`<br><sub>m=<re.Match object; span=(1, 6), match='&amp;'></sub> | `youtube_dl/utils.py:599` `r'&([^;]+;)', lambda m: _htmlentity_transform(m.group(1)), s)`<br><sub>m=<re.Match object; span=(0, 6), match='&&amp;'></sub> |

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
EE10["E10 ran calls: unescapeHTML('&&amp')"]:::ev
EE19["E19 line trace: unescapeHTML('&&amp')"]:::ev
EE20["E20 test before/after"]:::ev
DF1["splits at youtube_dl/utils.py:599"]:::warn
FF2["proven: unescapeHTML fails to decode &amp after…"]:::bad
DF2["splits at youtube_dl/utils.py:599"]:::warn
FF3["inconclusive: Existing test_unescape_html doesn…"]:::warn
EE9["E9 re-runs (flaky?)"]:::ev
FF4["proven: unescapeHTML breaks on consecutive '&' …"]:::bad
EE11["E11 ran calls: unescapeHTML('&&amp') +15"]:::ev
EE17["E17 ran calls: unescapeHTML('&&&&') +9"]:::ev
DF4["splits at youtube_dl/utils.py:599"]:::warn
FF5["proven: behaviour change shown by an agent's co…"]:::bad
EE12["E12 ran calls: unescapeHTML('&&amp') +11"]:::ev
EE21["E21 test before/after"]:::ev
DF5["splits at youtube_dl/utils.py:599"]:::warn
SRC --> EE10
EE10 --> FF1
SRC --> EE19
EE19 --> FF1
SRC --> EE20
EE20 --> FF1
FF1 -. where .-> DF1
EE10 --> FF2
EE19 --> FF2
FF2 -. where .-> DF2
SRC --> EE9
EE9 --> FF3
EE10 --> FF3
SRC --> EE11
EE11 --> FF4
SRC --> EE17
EE17 --> FF4
EE19 --> FF4
FF4 -. where .-> DF4
SRC --> EE12
EE12 --> FF5
EE19 --> FF5
SRC --> EE21
EE21 --> FF5
FF5 -. where .-> DF5
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F1: PR claim 'No behaviour change' is false
python -c "from youtube_dl.utils import unescapeHTML; print(repr(unescapeHTML('&&amp;')))"
# F5: behaviour change shown by an agent's contract
python -c "from youtube_dl.utils import unescapeHTML; print(repr(unescapeHTML('&&lt;')))"
```

🧪 **Draft PR with verified tests:** 2 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_youtube_dl_3_regression_ai_1.py` pass->fail, `test_verdict_probe_regression_real_youtube_dl_3_regression_ai_2.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- rejected (5%) PR claim 'No behaviour change' is true
- supported (95%) unescapeHTML function has changed behavior
- supported (95%) The change introduces an undeclared behavior change in HTML entity handling
- unresolved (80%) The regex change from r'&([^&;]+;)' to r'&([^;]+;)' in unescapeHTML changes how HTML entities are parsed, potentially breaking nested or consecutive entities

</details>

---
<sub>Case `real-youtube-dl-3-regression-ai` · 35 AI calls · 191246 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, openai/gpt-oss-120b, nvidia_nim/minimaxai/minimax-m3.1-flash · evidence sha256 `10775005883e` · re-check every fact without AI: `verdict replay real-youtube-dl-3-regression-ai` · Verdict never approves, merges or deploys.</sub>