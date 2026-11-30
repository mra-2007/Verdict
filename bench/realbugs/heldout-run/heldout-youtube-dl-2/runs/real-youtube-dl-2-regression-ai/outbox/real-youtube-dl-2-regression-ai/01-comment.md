## 🧑‍⚖️ Verdict (inconclusive)

> **Merge check: ✅ success** — nothing was proven against this change. Verdict never approves or merges.

**0 of 1 finding(s) proven by running code** on the old and new version. The AI chose what to test; code decided what is true.

| | Finding | Proof (run by code) | Result | Evidence |
|---|---|---|---|---|
| 🚨 | **Duplicate format_id handling changed from append to merge**<br><sub>undeclared behaviour change</sub> | Static diff check found nothing risky. | inconclusive | E1, E2, E3, E4 |

<details><summary>Full facts, AI assessments and Skeptic objections</summary>

**F1 · Duplicate format_id handling changed from append to merge** — inconclusive

- Fact (code): Static diff check found nothing risky. Public API unchanged.
- AI assessment (90%): The PR text claims 'No behaviour change' but the diff shows a clear behavior change: original code appended multiple format entries for representations with the same format_id (per DASH spec comment referencing issues #15111, #13919), while new code merges them by updating the existing format. The test data float_duration.mpd has two representations with id='318597' (audio and video), which would…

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
FF1["inconclusive: Duplicate format_id handling chan…"]:::warn
EE1["E1 diff scan"]:::ev
EE2["E2 API diff"]:::ev
EE3["E3 old tests on new code"]:::ev
SRC --> EE1
EE1 --> FF1
SRC --> EE2
EE2 --> FF1
SRC --> EE3
EE3 --> FF1
```

Grey: what was claimed · blue: experiments run by code · red/green/yellow: verdicts decided by code.

</details>

<details><summary>Hypotheses the agents investigated</summary>

- unresolved (60%) PR claim 'no behaviour change' is false - the refactor introduces behavioural differences in MPD format parsing
- unresolved (70%) Existing test test_parse_mpd_formats is insufficient to catch behavioural changes
- unresolved (50%) The refactor changes handling of edge cases in MPD parsing (empty values, missing attributes, etc.)
- unresolved (80%) The refactor changes duplicate format_id handling from append to merge, which could lose format entries in MPD manifests with non-unique representation IDs
- unresolved (70%) The refactor changes behavior for duplicate format_ids - old code creates separate entries, new code merges them
- unresolved (60%) The PR claim 'No behaviour change' is false
- unresolved (80%) The refactor changes behavior for duplicate format_ids: original appends multiple entries, new code merges into single entry
- unresolved (70%) The change may affect fragment/initialization handling when multiple representations share the same format_id
- unresolved (60%) Edge cases in MPD parsing (empty representations, missing format_id, etc.) may behave differently

</details>

---
<sub>Case `real-youtube-dl-2-regression-ai` · 35 AI calls · 219523 tokens · ~$0.0000 · models: nvidia_nim/nvidia/nemotron-3.5-lightning-30b-a3b, nvidia_nim/nvidia/nemotron-3-ultra-550b-a55b · evidence sha256 `216a35c41406` · re-check every fact without AI: `verdict replay real-youtube-dl-2-regression-ai` · Verdict never approves, merges or deploys.</sub>