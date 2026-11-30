## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 1 hidden behaviour change

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

**2 of 2 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false**<br><sub>claim false</sub> | `unescapeHTML('&&lt;')` → before: '&<' · now: '&&lt;' · **CHANGED** | **proven** | E6, E8, E9 |
| 🚨 | **unescapeHTML handles '&&lt;' differently after refactor**<br><sub>undeclared behaviour change</sub> | `unescapeHTML('&&lt;')` → before: '&<' · now: '&&lt;' · **CHANGED** | **proven** | E6, E8 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false** — **proven**

- Fact (code): Contracts run by code on base and head: `unescapeHTML('&&lt;')` (same as before): base returned '&<', head returned '&&lt;' -> CHANGED. The PR says its behaviour does not change, yet `unescapeHTML('&&lt;')` gives a different result on its code.
- AI assessment (95%): The regex change from r'&([^&;]+;)' to r'&([^;]+;)' alters parsing of strings with adjacent ampersands. Base treats '&' as a delimiter, head does not.

**F2 · unescapeHTML handles '&&lt;' differently after refactor** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `unescapeHTML('&&lt;')` (same as before): base returned '&<', head returned '&&lt;' -> CHANGED.
- AI assessment (95%): Base returns '&<' (parses &lt; as entity after first &), head returns '&&lt;' (treats entire &&lt; as one invalid entity). This affects any caller processing malformed or adjacent HTML entities.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`unescapeHTML('&&lt;')`** — old code returned **'&<'**, new code returned **'&&lt;'** *(evidence E8)*

| | Old code | New code |
|---|---|---|
| Same state until step 5 | `youtube_dl/utils.py:598` `return re.sub(`<br><sub>s='&&lt;'</sub> | `youtube_dl/utils.py:598` `return re.sub(`<br><sub>s='&&lt;'</sub> |
| **First difference** | `youtube_dl/utils.py:599` `r'&([^&;]+;)', lambda m: _htmlentity_transform(m.group(1)), s)`<br><sub>m=<re.Match object; span=(1, 5), match='&lt;'></sub> | `youtube_dl/utils.py:599` `r'&([^;]+;)', lambda m: _htmlentity_transform(m.group(1)), s)`<br><sub>m=<re.Match object; span=(0, 5), match='&&lt;'></sub> |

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
EE6["E6 ran calls: unescapeHTML('&amp&lt') +4"]:::ev
EE8["E8 line trace: unescapeHTML('&&lt')"]:::ev
EE9["E9 test before/after"]:::ev
DF1["splits at youtube_dl/utils.py:599"]:::warn
FF2["proven: unescapeHTML handles '&&lt' differently…"]:::bad
DF2["splits at youtube_dl/utils.py:599"]:::warn
SRC --> EE6
EE6 --> FF1
SRC --> EE8
EE8 --> FF1
SRC --> EE9
EE9 --> FF1
FF1 -. where .-> DF1
EE6 --> FF2
EE8 --> FF2
FF2 -. where .-> DF2
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F1: PR claim 'No behaviour change' is false
python -c "from youtube_dl.utils import unescapeHTML; print(repr(unescapeHTML('&&lt;')))"
```

🧪 **Draft PR with verified tests:** 1 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_youtube_dl_3_regression_ai_1.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- rejected (10%) The PR claim 'Small cleanup. No behaviour change.' is true
- supported (95%) unescapeHTML refactor introduces an undeclared behaviour change

</details>

---
<sub>Case `real-youtube-dl-3-regression-ai` · 8 AI calls · 38383 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, openai/gpt-oss-120b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b · evidence sha256 `836d030cff89` · re-check every fact without AI: `verdict replay real-youtube-dl-3-regression-ai` · Verdict never approves, merges or deploys.</sub>