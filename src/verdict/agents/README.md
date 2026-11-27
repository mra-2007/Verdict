# agents/ — how the teammate side plugs in

```python
from verdict.agents import run_case
from verdict.judge import Judge
from verdict.models import Case

verdict = run_case(case, llm, judge=Judge(repo_path), policy=policy, trace=trace, clerk=None, traces_dir="traces")
```

| Argument | Provided by | Must implement (see `verdict/interfaces.py`) |
|---|---|---|
| `llm` | `models_llm/` (built: `from verdict.models_llm import from_env`) | `complete(messages, tier="cheap"/"strong", json_mode=True, max_tokens=1500) -> LLMReply` |
| `policy` | `policy/` (teammate) | `check_tool`, `check_output`, `kill_switch_active`, `redact` (fallback: `BasicPolicy`) |
| `trace` | `trace/` (teammate) | `emit(TraceEvent)` (fallback: `ListTrace`) |
| `judge` | `judge/` (Ali) | `None` for text-only cases (Trap Pack 17/18): tools that need a checkout say so |
| text checks | `judge/static.py`, `judge/logparse.py` (teammate) | `static_diff_check(diff: str) -> dict` with `"flags": [{"type","file","line"}]`; `parse_ci_log(log: str) -> dict` with `failing, expected, received, env, exit_code`. Fallbacks in `agents/tools.py` are used until these exist. |
| memory | `clerk/` (teammate) | `recall_precedent(repo: str, signature: str) -> list[dict]` |

Flag types the facts layer understands: `install_script`, `outbound_host`, `env_access`, `secret`, `deleted_test`, `test_skip`, `ci_edit`, `dependency_change`.

The runner returns a `Verdict` and **never posts**. The Reporter renders it and executes `verdict.actions` through the Policy gate. For text-only cases put the raw diff in `case.meta["diff"]`.
