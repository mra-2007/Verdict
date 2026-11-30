## 🧑‍⚖️ Verdict — ❌ 1 false claim · 🚨 1 hidden behaviour change

> **Merge check: ❌ failure** — proven problems below; a maintainer decides. Verdict never approves or merges.

**2 of 4 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| ❌ | **PR claim 'No behaviour change' is false - disp_trim ANSI reset handling changed**<br><sub>claim false</sub> | `disp_trim('\x1b[31mhello\x1b[0m', 10)` → before: '\x1b[31mhello\x1b[0m' · now: '\x1b[31mhello\x1b[0m\x1b[0m' · **CHANGED** | **proven** | E5, E22, E23 |
| 🚨 | **disp_trim adds duplicate ANSI reset codes**<br><sub>undeclared behaviour change</sub> | `disp_trim('\x1b[31mhello\x1b[0m', 10)` → before: '\x1b[31mhello\x1b[0m' · now: '\x1b[31mhello\x1b[0m\x1b[0m' · **CHANGED** | **proven** | E5, E7, E16, E18 |
| ⚠️ | **No tests cover format_meter or disp_trim**<br><sub>weak tests</sub> | None of 0 planted bugs in the changed lines were caught by the tests. | cannot verify | E3, E4 |
| ✅ | **format_meter refactoring is behavior-preserving (style change only)**<br><sub>claim verified</sub> | No experiment proved this. | cannot verify | — |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · PR claim 'No behaviour change' is false - disp_trim ANSI reset handling changed** — **proven**

- Fact (code): Contracts run by code on base and head: `disp_trim('\x1b[31mhello\x1b[0m', 10)` (same as before): base returned '\x1b[31mhello\x1b[0m', head returned '\x1b[31mhello\x1b[0m\x1b[0m' -> CHANGED; `disp_trim('\x1b[31mhello\x1b[0m', 5)` (same as before): base returned '\x1b[31mhello\x1b[0m', head returned '\x1b[31mhello\x1b[0m\x1b[0m' -> CHANGED; `disp_trim('hello\x1b[0m', 5)` (same as before): base returned 'hello\x1b[0m', head returned 'hello\x1b[0m\x1b[0m' -> CHANGED. The PR says its behaviour does not change, yet `disp_trim('\x1b[31mhello\x1b[0m', 10)` gives a different result on its code.
- AI assessment (99%): The disp_trim function behavior changed: old code checked if ANSI was present in original data AND still present after trimming, and only added reset if data didn't already end with '\x1b[0m'. New code only checks if ANSI is present after trimming and ALWAYS adds reset. This produces duplicate reset codes (e.g., '\x1b[31mhello\x1b[0m' becomes '\x1b[31mhello\x1b[0m\x1b[0m]' when trimmed).

**F3 · disp_trim adds duplicate ANSI reset codes** — **proven**

- Fact (code): Contracts run by code on base and head (written by an agent): `disp_trim('\x1b[31mhello\x1b[0m', 10)` (same as before): base returned '\x1b[31mhello\x1b[0m', head returned '\x1b[31mhello\x1b[0m\x1b[0m' -> CHANGED; `disp_trim('\x1b[31mhello\x1b[0m', 5)` (same as before): base returned '\x1b[31mhello\x1b[0m', head returned '\x1b[31mhello\x1b[0m\x1b[0m' -> CHANGED; `disp_trim('hello\x1b[0m', 5)` (same as before): base returned 'hello\x1b[0m', head returned 'hello\x1b[0m\x1b[0m' -> CHANGED. Contracts run by code on base and head (proposed by the attack council, 2 model(s)): `disp_trim("\033[31mred\033[0m", 3)` (same as before): base returned '\x1b[31mred\x1b[0m', head returned '\x1b[31mred\x1b[0m\x1b[0m' -> CHANGED; `disp_trim("\033[31mred\033[0m", 5)` (same as before): base returned '\x1b[31mred\x1b[0m', head returned '\x1b[31mred\x1b[0m\x1b[0m' -> CHANGED; `disp_trim("\033[31mred\033[0m",…
- AI assessment (98%): When input like '\x1b[31mhello\x1b[0m' is passed to disp_trim, base returns it unchanged but head returns '\x1b[31mhello\x1b[0m\x1b[0m' (duplicate reset). This affects all tqdm progress bars with colored output.

**F4 · No tests cover format_meter or disp_trim** — cannot verify

- Fact (code): None of 0 planted bugs in the changed lines were caught by the tests. 0 existing test(s) from base fail on the new code.
- AI assessment (95%): Baseline checks show 0 existing tests reach the changed functions (E3), and 0 planted bugs in changed lines were caught (E4). The behavior change would not be detected by current test suite.

**F2 · format_meter refactoring is behavior-preserving (style change only)** — cannot verify

- Fact (code): No experiment proved this.
- AI assessment (95%): The format_meter change in std.py is purely a style change from ternary expression to if statement with identical logic. No behavior change expected or observed.

</details>

🔬 **Where the old and the new code part ways** — the proving call, run line by line on both versions in the sandbox and aligned by program state (code only, no AI):

**`disp_trim('\x1b[31mhello\x1b[0m', 10)`** — old code returned **'\x1b[31mhello\x1b[0m'**, new code returned **'\x1b[31mhello\x1b[0m\x1b[0m'** *(evidence E22)*

| | Old code | New code |
|---|---|---|
| Same state until step 30 | `tqdm/utils.py:363` `ansi_present = bool(RE_ANSI.search(data))`<br><sub>data='\x1b[31mhello\x1b[0m', length=10</sub> | `tqdm/utils.py:363` `while disp_len(data) > length: # carefully delete one char at a time`<br><sub>data='\x1b[31mhello\x1b[0m', length=10</sub> |
| **First difference** | `tqdm/utils.py:364` `while disp_len(data) > length: # carefully delete one char at a time`<br><sub>length=10, ansi_present=True</sub> | `tqdm/utils.py:353` `return _text_width(RE_ANSI.sub('', data))` |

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
EE5["E5 ran calls: disp_trim('x1b[31mhellox1b[0m', 1…"]:::ev
EE22["E22 line trace: disp_trim('x1b[31mhellox1b[0m',…"]:::ev
EE23["E23 test before/after"]:::ev
DF1["splits at tqdm/utils.py:353"]:::warn
FF3["proven: disp_trim adds duplicate ANSI reset cod…"]:::bad
EE7["E7 ran calls: disp_trim(033[31mred033[0m, 3) +15"]:::ev
EE16["E16 ran calls: disp_trim(u001b[31mhellou001b[0m…"]:::ev
DF3["splits at tqdm/utils.py:353"]:::warn
FF4["cannot_verify: No tests cover format_meter or d…"]:::warn
EE3["E3 old tests on new code"]:::ev
EE4["E4 planted bugs"]:::ev
SRC --> EE5
EE5 --> FF1
SRC --> EE22
EE22 --> FF1
SRC --> EE23
EE23 --> FF1
FF1 -. where .-> DF1
EE5 --> FF3
SRC --> EE7
EE7 --> FF3
SRC --> EE16
EE16 --> FF3
FF3 -. where .-> DF3
SRC --> EE3
EE3 --> FF4
SRC --> EE4
EE4 --> FF4
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

**Check it yourself** (no Verdict needed; run in the repository at the old and the new commit):

```
# F1: PR claim 'No behaviour change' is false - disp_trim ANSI reset handling changed
python -c "from tqdm.utils import disp_trim; print(repr(disp_trim('hello\x1b[0m', 5)))"
# F3: disp_trim adds duplicate ANSI reset codes
python -c "from tqdm.utils import disp_trim; print(repr(disp_trim('abc\033[0m', 3)))"
```

🧪 **Draft PR with verified tests:** 2 test(s) generated from the proofs above (verified: `test_verdict_probe_regression_real_tqdm_2_regression_ai_1.py` pass->fail, `test_verdict_probe_regression_real_tqdm_2_regression_ai_2.py` pass->fail).

<details><summary>Hypotheses the agents investigated</summary>

- rejected (2%) PR claim 'No behaviour change' is true
- rejected (10%) format_meter refactoring changes output formatting
- supported (98%) disp_trim refactoring changes display trimming behavior
- unresolved (70%) Edge cases in formatting (empty, unicode, wide chars) behave differently
- supported (90%) The refactoring in format_meter (std.py) is behavior-preserving - just a style change from ternary to if statement
- supported (99%) The refactoring in disp_trim (utils.py) changes ANSI reset handling behavior - it now adds reset codes in cases where the old code wouldn't have
- supported (99%) The PR claim 'No behaviour change' is false due to the disp_trim change
- supported (90%) disp_trim adds duplicate ANSI reset codes when input already ends with reset
- unresolved (50%) format_meter behavior changed for ncols=0 or None cases
- unresolved (70%) disp_trim mishandles unicode/wide characters at column boundaries
- unresolved (70%) disp_trim mishandles empty strings or strings exactly at ncols boundary
- unresolved (60%) disp_trim mishandles strings with nested/multiple ANSI codes

</details>

---
<sub>Case `real-tqdm-2-regression-ai` · 35 AI calls · 204172 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b, nvidia_nim/minimaxai/minimax-m3.1-flash, openai/gpt-oss-120b · evidence sha256 `1cf14087d016` · re-check every fact without AI: `verdict replay real-tqdm-2-regression-ai` · Verdict never approves, merges or deploys.</sub>