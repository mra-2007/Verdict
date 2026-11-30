## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 1 hidden behaviour change

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

**2 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false for unified_timestamp**<br><sub>claim false</sub> | `unified_timestamp('15 Jan 2020 14:30:00 GMT')` → before: 1579098600 · now: raised AttributeError · **CHANGED** | **proven** | E6, E9, E18, E19 |
| 🚨 | **unified_timestamp regression for RFC 2822 date formats**<br><sub>undeclared behaviour change</sub> | `unified_timestamp('15 Jan 2020 14:30:00 GMT')` → before: 1579098600 · now: raised AttributeError · **CHANGED** | **proven** | E6, E9, E5, E13 |
| ⚠️ | **Test coverage missing for RFC 2822 date formats in unified_timestamp**<br><sub>weak tests</sub> | `test/test_utils.py::TestUtil::test_unified_timestamps` passed 1/1 runs on 2ed3442. | inconclusive | E4, E8 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false for unified_timestamp** — **proven**

- Fact (code): Contracts run by code on base and head: `unified_timestamp('15 Jan 2020 14:30:00 GMT')` (same as before): base returned 1579098600, head raised AttributeError -> CHANGED; `unified_timestamp('Wed, 15 Jan 2020 14:30:00 GMT')` (same as before): base returned 1579098600, head raised AttributeError -> CHANGED; `unified_timestamp('Wed, 15 Jan 2020 14:30:00 GMT')` (same as before): base returned 1579098600, head raised AttributeError -> CHANGED. The PR says its behaviour does not change, yet `unified_timestamp('15 Jan 2020 14:30:00 GMT')` gives a different result on its code.
- AI assessment (95%): The refactored unified_timestamp crashes with AttributeError for RFC 2822 date formats (e.g., 'Wed, 15 Jan 2020 14:30:00 GMT') that worked correctly on base. The fallback parser incorrectly calls .timetuple() on the tuple returned by email.utils.parsedate_tz().

**F2 · unified_timestamp regression for RFC 2822 date formats** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `unified_timestamp('15 Jan 2020 14:30:00 GMT')` (same as before): base returned 1579098600, head raised AttributeError -> CHANGED; `unified_timestamp('Wed, 15 Jan 2020 14:30:00 GMT')` (same as before): base returned 1579098600, head raised AttributeError -> CHANGED. Contracts run by code on base and head (written by an agent): `unified_timestamp('Wed, 15 Jan 2020 14:30:00 GMT')` (same as before): base returned 1579098600, head raised AttributeError -> CHANGED; `unified_timestamp('Mon, 01 Jan 2024 00:00:00 +0000')` (same as before): base returned 1704067200, head raised AttributeError -> CHANGED.
- AI assessment (95%): Valid RFC 2822 date strings with timezone abbreviations (GMT, +0000, etc.) now raise AttributeError instead of returning Unix timestamps. This affects extractors that parse JSON-LD or other metadata with RFC 2822 dates.

**F3 · Test coverage missing for RFC 2822 date formats in unified_timestamp** — inconclusive

- Fact (code): `test/test_utils.py::TestUtil::test_unified_timestamps` passed 1/1 runs on 2ed3442. None of 0 planted bugs in the changed lines were caught by the tests.
- AI assessment (90%): The existing test_unified_timestamps test covers ISO formats, US/EU date formats, and Unix timestamps but not RFC 2822 formats with timezone abbreviations. The mutate baseline (E4) found 0 planted bugs caught, confirming weak test coverage for the changed lines.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`unified_timestamp('15 Jan 2020 14:30:00 GMT')`** — old code returned **1579098600**, new code raised **AttributeError** *(evidence E18)*

| | Old code | New code |
|---|---|---|
| Same state until step 3 | `youtube_dl/utils.py:1104` `pm_delta = 12 if re.search(r'(?i)PM', date_str) else 0`<br><sub>date_str='15 Jan 2020 14:30:00 GMT', day_first=True</sub> | `youtube_dl/utils.py:1104` `pm_delta = datetime.timedelta(hours=12 if re.search(r'(?i)PM', date_str) else 0)`<br><sub>date_str='15 Jan 2020 14:30:00 GMT', day_first=True</sub> |
| **First difference** | `youtube_dl/utils.py:1105` `timezone, date_str = extract_timezone(date_str)`<br><sub>pm_delta=0</sub> | `youtube_dl/utils.py:1105` `timezone, date_str = extract_timezone(date_str)`<br><sub>pm_delta=datetime.timedelta(0)</sub> |

<details><summary>🕸️ Proof graph: what was checked, by which experiment, and the verdict</summary>

```mermaid
flowchart LR
classDef bad fill:#fdecea,stroke:#d93025,color:#202124
classDef good fill:#e6f4ea,stroke:#188038,color:#202124
classDef ev fill:#e8f0fe,stroke:#1a73e8,color:#202124
classDef src fill:#f1f3f4,stroke:#5f6368,color:#202124
classDef warn fill:#fef7e0,stroke:#e37400,color:#202124
SRC["the change"]:::src
FF1["proven: PR claim 'No behaviour change' is false…"]:::bad
EE6["E6 ran calls: unified_timestamp('2020-01-15 14:…"]:::ev
EE9["E9 ran calls: unified_timestamp('Wed, 15 Jan 20…"]:::ev
EE18["E18 line trace: unified_timestamp('15 Jan 2020 …"]:::ev
DF1["splits at youtube_dl/utils.py:1105"]:::warn
FF2["proven: unified_timestamp regression for RFC 28…"]:::bad
EE5["E5 ran calls: unified_timestamp('15 Jan 2020 02…"]:::ev
DF2["splits at youtube_dl/utils.py:1105"]:::warn
FF3["inconclusive: Test coverage missing for RFC 282…"]:::warn
EE4["E4 planted bugs"]:::ev
EE8["E8 re-runs (flaky?)"]:::ev
SRC --> EE6
EE6 --> FF1
SRC --> EE9
EE9 --> FF1
SRC --> EE18
EE18 --> FF1
FF1 -. where .-> DF1
EE6 --> FF2
EE9 --> FF2
SRC --> EE5
EE5 --> FF2
FF2 -. where .-> DF2
SRC --> EE4
EE4 --> FF3
SRC --> EE8
EE8 --> FF3
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F1: PR claim 'No behaviour change' is false for unified_timestamp
python -c "from youtube_dl.utils import unified_timestamp; print(repr(unified_timestamp('15 Jan 2020 14:30:00 GMT')))"
# F2: unified_timestamp regression for RFC 2822 date formats
python -c "from youtube_dl.utils import unified_timestamp; print(repr(unified_timestamp('Jan 1 2013 12:00 PM')))"
```

🧪 **Draft PR with verified tests:** 2 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_youtube_dl_5_regression_ai_1.py` pass->fail, `test_verdict_probe_regression_real_youtube_dl_5_regression_ai_2.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- rejected (5%) PR claim 'No behaviour change' is true for unified_timestamp
- supported (95%) unified_timestamp has changed behavior for some edge cases (timezone, format variations)
- supported (95%) The refactor simplified logic but may have introduced a regression
- unresolved (80%) The PR introduces a bug in unified_timestamp where pm_delta is now a timedelta object but used incorrectly in the email.utils.parsedate_tz fallback path
- supported (90%) The AttributeError is caused by calling .timetuple() on a timetuple (which is already a struct_time)
- unresolved (70%) There are additional edge cases not tested by the council (empty strings, None, various date formats)

</details>

---
<sub>Case `real-youtube-dl-5-regression-ai` · 35 AI calls · 209642 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, nvidia_nim/minimaxai/minimax-m3.1-flash, openai/gpt-oss-120b · evidence sha256 `51875595f100` · re-check every fact without AI: `verdict replay real-youtube-dl-5-regression-ai` · Verdict never approves, merges or deploys.</sub>