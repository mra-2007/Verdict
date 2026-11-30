## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 1 hidden behaviour change

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

*A proven undeclared behaviour change was identified: `unified_timestamp` raises `AttributeError` on valid RFC 2822 and AM/PM date strings, indicating a regression. The PR's claim of 'no behaviour change' is proven false, as identical timestamp inputs produce different results between base and head. Furthermore, existing tests were found inconclusive for timezone edge cases, with multiple date format changes detected in head.*

**2 of 3 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false - unified_timestamp regression**<br><sub>claim false</sub> | `unified_timestamp('Dec 31, 2020 11:59 PM')` → before: 1609459140 · now: raised AttributeError · **CHANGED** | **proven** | E5, E6, E12, E14 |
| 🚨 | **unified_timestamp regression: AttributeError on valid RFC 2822 and AM/PM date strings**<br><sub>undeclared behaviour change</sub> | `unified_timestamp('Jan 2, 2020 3:04 PM')` → before: 1577977440 · now: raised AttributeError · **CHANGED** | **proven** | E8, E9, E10, E5 |
| ⚠️ | **Existing test test_unified_timestamps doesn't cover timezone edge cases**<br><sub>weak tests</sub> | `unified_timestamp('Jan 2, 2020 3:04 PM')` → before: 1577977440 · now: raised AttributeError · **CHANGED** | inconclusive | E7 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false - unified_timestamp regression** — **proven**

- Fact (code): Contracts run by code on base and head: `unified_timestamp('Dec 31, 2020 11:59 PM')` (same as before): base returned 1609459140, head raised AttributeError -> CHANGED; `unified_timestamp('31 Dec 2020 11:59 PM')` (same as before): base returned 1609459140, head raised AttributeError -> CHANGED. The PR says its behaviour does not change, yet `unified_timestamp('Dec 31, 2020 11:59 PM')` gives a different result on its code.
- AI assessment (95%): The refactor changed the fallback timestamp parsing from email.utils.parsedate_tz to parse_iso8601, which fails to parse ISO8601 dates with timezone offsets (+00:00 or Z suffix). This is a behavior change that breaks timestamp extraction for common date formats.

**F3 · unified_timestamp regression: AttributeError on valid RFC 2822 and AM/PM date strings** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `unified_timestamp('Jan 2, 2020 3:04 PM')` (same as before): base returned 1577977440, head raised AttributeError -> CHANGED; `unified_timestamp('Jan 2, 2020 3:04 AM')` (same as before): base returned 1577934240, head raised AttributeError -> CHANGED; `unified_timestamp('Jan 2, 2020 12:00 PM')` (same as before): base returned 1578009600, head raised AttributeError -> CHANGED; `unified_timestamp('Jan 2, 2020 12:00 AM')` (same as before): base returned 1577966400, head raised AttributeError -> CHANGED. Contracts run by code on base and head (written by an agent): `unified_timestamp('Thu, 02 Jan 2020 15:04:05 +0000')` (same as before): base returned 1577977445, head raised AttributeError -> CHANGED; `unified_timestamp('02 Jan 2020 15:04:05 GMT')` (same as before): base returned 1577977445, head raised AttributeError -> CHANGED; …
- AI assessment (95%): The refactoring in youtube_dl/utils.py changed the fallback path in unified_timestamp() from `calendar.timegm(timetuple) + pm_delta * 3600` to `calendar.timegm(timetuple.timetuple())`. However, `email.utils.parsedate_tz()` returns a tuple, not a datetime object, so calling `.timetuple()` on it raises AttributeError. This breaks parsing of RFC 2822 dates and dates with AM/PM suffixes that fall thr…

**F2 · Existing test test_unified_timestamps doesn't cover timezone edge cases** — inconclusive

- Fact (code): Contracts run by code on base and head (proposed by the attack council, 2 model(s)): `unified_timestamp('Jan 2, 2020 3:04 PM')` (same as before): base returned 1577977440, head raised AttributeError -> CHANGED; `unified_timestamp('Jan 2, 2020 3:04 AM')` (same as before): base returned 1577934240, head raised AttributeError -> CHANGED; `unified_timestamp('Jan 2, 2020 12:00 PM')` (same as before): base returned 1578009600, head raised AttributeError -> CHANGED; `unified_timestamp('Jan 2, 2020 12:00 AM')` (same as before): base returned 1577966400, head raised AttributeError -> CHANGED (+12 more, 11 changed/broken in total).
- AI assessment (90%): The existing test passes on both base and head but doesn't test ISO8601 dates with timezone offsets, which are now broken. The test suite is insufficient to catch this regression.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`unified_timestamp('Dec 31, 2020 11:59 PM')`** — old code returned **1609459140**, new code raised **AttributeError** *(evidence E12)*

| | Old code | New code |
|---|---|---|
| Same state until step 3 | `youtube_dl/utils.py:1104` `pm_delta = 12 if re.search(r'(?i)PM', date_str) else 0`<br><sub>date_str='Dec 31 2020 11:59 PM', day_first=True</sub> | `youtube_dl/utils.py:1104` `pm_delta = datetime.timedelta(hours=12 if re.search(r'(?i)PM', date_str) else 0)`<br><sub>date_str='Dec 31 2020 11:59 PM', day_first=True</sub> |
| **First difference** | `youtube_dl/utils.py:1105` `timezone, date_str = extract_timezone(date_str)`<br><sub>pm_delta=12</sub> | `youtube_dl/utils.py:1105` `timezone, date_str = extract_timezone(date_str)`<br><sub>pm_delta=datetime.timedelta(seconds=43200)</sub> |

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
EE5["E5 ran calls: unified_timestamp('12/31/2020 11:…"]:::ev
EE6["E6 ran calls: unified_timestamp('December 21, 2…"]:::ev
EE12["E12 line trace: unified_timestamp('Dec 31, 2020…"]:::ev
DF1["splits at youtube_dl/utils.py:1105"]:::warn
FF2["inconclusive: Existing test test_unified_timest…"]:::warn
EE7["E7 ran calls: unified_timestamp('Jan 2, 2020 3:…"]:::ev
FF3["proven: unified_timestamp regression: Attribute…"]:::bad
EE8["E8 ran calls: unified_timestamp('Jan 2, 2020 3:…"]:::ev
EE9["E9 ran calls: unified_timestamp('Thu, 02 Jan 20…"]:::ev
EE10["E10 test before/after"]:::ev
DF3["splits at youtube_dl/utils.py:1105"]:::warn
SRC --> EE5
EE5 --> FF1
SRC --> EE6
EE6 --> FF1
SRC --> EE12
EE12 --> FF1
FF1 -. where .-> DF1
SRC --> EE7
EE7 --> FF2
SRC --> EE8
EE8 --> FF3
SRC --> EE9
EE9 --> FF3
SRC --> EE10
EE10 --> FF3
FF3 -. where .-> DF3
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F1: PR claim 'No behaviour change' is false - unified_timestamp regression
python -c "from youtube_dl.utils import unified_timestamp; print(repr(unified_timestamp('31 Dec 2020 11:59 PM')))"
# F3: unified_timestamp regression: AttributeError on valid RFC 2822 and AM/PM date s…
python -c "from youtube_dl.utils import unified_timestamp; print(repr(unified_timestamp('Jan 2, 2020 3:04 PM')))"
```

🧪 **Draft PR with verified tests:** 2 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_youtube_dl_5_regression_ai_1.py` pass->fail, `test_verdict_probe_regression_real_youtube_dl_5_regression_ai_2.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- unresolved (50%) PR claim 'No behaviour change' is true for unified_timestamp
- unresolved (50%) PR claim 'No behaviour change' is false - unified_timestamp has behavior changes
- unresolved (60%) The refactor changes timestamp parsing logic for edge cases
- unresolved (40%) Existing test test_unified_timestamps is sufficient to catch behavior changes
- supported (90%) The refactoring of unified_timestamp introduced a regression where PM/AM handling is broken, causing AttributeError on valid inputs

</details>

---
<sub>Case `real-youtube-dl-5-regression-ai` · 33 AI calls · 186758 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, nvidia_nim/minimaxai/minimax-m3.1-flash, openai/gpt-oss-120b · evidence sha256 `f0d327462c05` · re-check every fact without AI: `verdict replay real-youtube-dl-5-regression-ai` · Verdict never approves, merges or deploys.</sub>