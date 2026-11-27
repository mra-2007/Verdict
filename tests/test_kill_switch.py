"""Kill switch: measured stop time (reported in SAFETY.md)."""
import os
import sys
import threading
import time

from verdict.agents import run_case
from verdict.agents.board import HypothesisBoard
from verdict.interfaces import BasicPolicy, ScriptedLLM
from verdict.judge import Judge, LocalSandbox
from verdict.models import Case

SLOW = "import time\n\ndef test_slow():\n    time.sleep(60)\n"


def test_kill_switch_stops_a_running_test_fast(tmp_path):
    flag = {"on": False}
    sb = LocalSandbox(stop_check=lambda: flag["on"])
    threading.Timer(0.5, lambda: flag.update(on=True)).start()
    t0 = time.monotonic()
    res = sb.run([sys.executable, "-c", "import time; time.sleep(60)"], cwd=str(tmp_path))
    elapsed = time.monotonic() - t0
    assert res.stopped and res.exit_code == 130 and elapsed < 3.0, elapsed


def test_kill_switch_stops_a_whole_case_mid_experiment(mini_repo, tmp_path):
    repo, s = mini_repo
    stop = tmp_path / "STOP"
    policy = BasicPolicy(stop_file=str(stop))
    replies = [
        {"reasoning": "h", "update_hypotheses": {"add": [{"text": "slow test reveals the bug"}]},
         "hypothesis_id": "H1", "tool": "dispatch_subagent", "args": {"name": "build_doctor", "goal": "g"}},
    ]

    def model(messages, tier):
        role = messages[0]["content"]
        if "Build Doctor" in role:
            n = sum(1 for m in messages if m["role"] == "assistant")
            if n == 0:
                return {"reasoning": "w", "update_hypotheses": {"add": [{"text": "x"}]}, "hypothesis_id": "H1",
                        "tool": "write_test", "args": {"content": SLOW}}
            return {"reasoning": "run it", "hypothesis_id": "H1", "tool": "run_tests",
                    "args": {"ref": "head", "test": "probe:P1"}}
        if "Lead Investigator" in role and replies:
            return replies.pop(0)
        return {"finish": {"findings": []}}

    case = Case(case_id="ks", type="build_failure", base_ref=s["c1"], head_ref=s["c3"], ci_log="FAIL",
                meta={"last_green": s["c1"]})
    threading.Timer(3.0, lambda: stop.write_text("stop")).start()
    t0 = time.monotonic()
    v = run_case(case, ScriptedLLM(fn=model), judge=Judge(repo), policy=policy, traces_dir=str(tmp_path))
    stop_time = time.monotonic() - t0 - 3.0
    assert v.status.value == "stopped", v.status
    assert stop_time < 3.0, f"case took {stop_time:.1f}s to stop after the kill switch"
