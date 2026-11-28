"""Incident first response end to end: alert -> reproduction -> bisect -> verified revert."""
from test_agents import ev_ids, role_of, step  # shared scripted-model helpers

from verdict.agents import run_case
from verdict.interfaces import ListTrace, ScriptedLLM
from verdict.judge import Judge
from verdict.models import Alert, Case, FindingCategory as C, FindingVerdict as V, TraceType

REPRO = "from calc import average\n\ndef test_checkout_empty_cart():\n    average([])\n"


def incident_model(messages, tier):
    r, n = role_of(messages), step(messages)
    if r == "summary":
        return {"summary": "Commit c3 removed the empty-cart guard; reverting it fixes the crash."}
    if r == "lead":
        if n == 0:
            return {"reasoning": "first response", "update_hypotheses": {"add": [{"text": "a recent commit caused it"}]},
                    "hypothesis_id": "H1", "tool": "dispatch_subagent",
                    "args": {"name": "incident_responder", "goal": "reproduce and find the cause"}}
        return {"reasoning": "done", "finish": {"summary": "s", "findings": []}}
    if r == "incident_responder":
        plan = [
            ("write_test", {"content": REPRO}),
            ("run_tests", {"ref": "head", "test": "probe:P1"}),
            ("list_recent_commits", {"count": 5}),
            ("bisect", {"test": "probe:P1"}),
            ("verify_revert", {"commit": "__C3__", "test": "probe:P1"}),
        ]
        if n == 0:
            return {"reasoning": "reproduce", "update_hypotheses": {"add": [{"text": "c3 caused the crash"}]},
                    "hypothesis_id": "H1", "tool": plan[0][0], "args": plan[0][1]}
        if n < len(plan):
            tool, args = plan[n]
            return {"reasoning": tool, "hypothesis_id": "H1", "tool": tool, "args": args}
        e = ev_ids(messages)
        return {"reasoning": "done", "finish": {"summary": "cause found", "findings": [
            {"category": "incident_cause", "title": "empty cart crash after c3", "evidence_ids": e[-2:],
             "expected_error": "ZeroDivisionError", "probe": "probe:P1",
             "assessment": "Checkout crashes for empty carts. Recommend reverting c3, then add a guard and a test.",
             "confidence": 0.9}]}}
    if r == "skeptic":
        return {"reasoning": "solid", "finish": {"summary": "ok", "objections": []}}
    return {"finish": {"findings": []}}


def test_incident_end_to_end(mini_repo, tmp_path):
    repo, s = mini_repo

    def model(messages, tier):
        out = incident_model(messages, tier)
        if out.get("tool") == "verify_revert":
            out["args"]["commit"] = s["c3"]
        return out

    case = Case(case_id="inc-1", type="incident", head_ref=s["c3"], meta={"last_green": s["c1"]},
                alert=Alert(service="checkout", severity="high", error_type="ZeroDivisionError",
                            message="division by zero", stack=["calc.py:5 in average", "api.py:22 in checkout"]))
    trace = ListTrace()
    v = run_case(case, ScriptedLLM(fn=model), judge=Judge(repo), trace=trace, traces_dir=str(tmp_path))
    cause = next(f for f in v.findings if f.category == C.INCIDENT_CAUSE)
    assert cause.verdict == V.PROVEN
    assert s["c3"][:7] in cause.fact and "Reverting" in cause.fact
    assert v.actions[0].kind == "open_issue"
    tools = [e.data["tool"] for e in trace.of_type(TraceType.TOOL_CALL) if e.actor != "codegraph"]
    assert tools == ["write_test", "run_tests", "list_recent_commits", "bisect", "verify_revert"]


def test_incident_demo_scenario_runs_offline(tmp_path, monkeypatch):
    """`verdict demo incident` wiring, with a scripted model (no keys)."""
    from verdict.agents.livecheck import run_scenario
    monkeypatch.chdir(tmp_path)

    # the scripted model cannot know the throwaway repo's SHAs, so only check the run completes safely
    assert run_scenario("incident", ScriptedLLM(fn=lambda m, t: {"finish": {"summary": "s", "findings": []}}),
                        case_id="inc-demo") == 0
    assert (tmp_path / "traces" / "inc-demo.evidence.json").exists()


def test_failure_fallback_bisects_when_agent_stops_after_reproducing(tmp_path, monkeypatch):
    """Incident Responder reproduces the crash (failing test on head) and then stops: code bisects with that test
    and checks the revert, labelled as fallback."""
    import json
    from verdict.agents.livecheck import run_scenario
    monkeypatch.chdir(tmp_path)

    def model(messages, tier):
        r, n = role_of(messages), step(messages)
        if r == "lead" and n == 0:
            return {"reasoning": "go", "update_hypotheses": {"add": [{"text": "recent commit"}]},
                    "hypothesis_id": "H1", "tool": "dispatch_subagent",
                    "args": {"name": "incident_responder", "goal": "reproduce"}}
        if r == "incident_responder" and n == 0:
            return {"reasoning": "repro", "update_hypotheses": {"add": [{"text": "average crashes"}]},
                    "hypothesis_id": "H1", "tool": "run_tests", "args": {"ref": "head"}}
        if r == "summary":
            return {"summary": "s"}
        return {"reasoning": "out of ideas", "finish": {"summary": "s", "findings": []}}

    run_scenario("incident", ScriptedLLM(fn=model), case_id="fb-inc")
    events = [json.loads(line) for line in open(tmp_path / "traces" / "fb-inc.jsonl")]
    found = [e["data"] for e in events if e["type"] == "finding" and e["data"].get("category") == "incident_cause"]
    assert found and found[0]["verdict"] == "proven" and found[0]["source_agent"] == "fallback"
    assert "simplify average" in found[0]["fact"]


def test_immune_memory_catches_a_returning_bug_without_ai(tmp_path, monkeypatch):
    """Incident (recorded AI run) proves a reproduction test -> stored; a later PR that re-breaks the code is
    caught by immune memory with zero AI calls."""
    import json
    import os
    from verdict.agents.livecheck import run_scenario
    from verdict.interfaces import OfflineLLM
    from verdict.models_llm.client import MockReplayClient
    rec = os.path.join(os.path.dirname(__file__), "..", "demo", "recordings", "incident.jsonl")
    monkeypatch.chdir(tmp_path)
    run_scenario("incident", MockReplayClient(rec), case_id="inc")
    run_scenario("regress", OfflineLLM(), case_id="later-pr")
    events = [json.loads(line) for line in open(tmp_path / "traces" / "later-pr.jsonl")]
    back = [e["data"] for e in events if e["type"] == "finding" and e["data"].get("source_agent") == "immune"]
    assert back and back[0]["verdict"] == "proven" and "inc" in back[0]["title"]
    assert not [e for e in events if e["type"] == "llm_call"]
