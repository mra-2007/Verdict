import json
import os

from test_agents import CANARY, LOG, build_model, make_pr_case, pr_model

from verdict.agents import run_case
from verdict.cli import main as cli
from verdict.interfaces import BasicPolicy, ListTrace, ScriptedLLM
from verdict.judge import Judge
from verdict.models import Case, OutputAction, TraceType
from verdict.replay import replay
from verdict.report import FileOutbox, apply_actions, render_comment


def test_report_renders_and_publishes_through_policy(mini_repo, tmp_path):
    repo, s = mini_repo
    case = make_pr_case(s)
    trace = ListTrace()
    v = run_case(case, ScriptedLLM(fn=pr_model), judge=Judge(repo), trace=trace, traces_dir=str(tmp_path))
    body = render_comment(v, case)
    assert "Fixes #12" in body and "**proven**" in body and "verdict replay pr-7" in body and CANARY not in body
    v.actions.append(OutputAction(kind="open_draft_pr", payload={"branch": "main", "files": {"x.py": "x"}}))
    out = FileOutbox(str(tmp_path / "outbox"))
    results = apply_actions(v, case, BasicPolicy(stop_file=str(tmp_path / "S")), out, trace)
    kinds = {r["kind"]: r for r in results}
    assert kinds["post_comment"]["allowed"] and kinds["add_labels"]["allowed"]
    assert not kinds["open_draft_pr"]["allowed"] and kinds["open_draft_pr"]["rule"] == "branch_not_allowed"
    assert any(f.endswith("comment.md") for f in out.written)
    assert trace.of_type(TraceType.POLICY_DECISION)[-1].data["rule"] == "branch_not_allowed"


def test_replay_confirms_facts_without_ai(mini_repo, tmp_path):
    repo, s = mini_repo
    case = Case(case_id="build-r", type="build_failure", base_ref=s["c1"], head_ref=s["c3"], ci_log=LOG,
                meta={"last_green": s["c1"]})
    v = run_case(case, ScriptedLLM(fn=build_model), judge=Judge(repo), traces_dir=str(tmp_path))
    data = json.load(open(v.evidence_file))
    assert data["repo"] and "s3cr3t" not in open(v.evidence_file).read()
    res = replay("build-r", traces_dir=str(tmp_path))
    assert res.ok() and res.matched >= 4, res.rows


def test_cli_doctor_stop_resume(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert cli(["doctor"]) == 0
    assert cli(["stop"]) == 0 and os.path.exists(os.path.join(".verdict", "STOP"))
    assert BasicPolicy().kill_switch_active("any-case")
    assert cli(["resume"]) == 0 and not os.path.exists(os.path.join(".verdict", "STOP"))
    out = capsys.readouterr().out
    assert "Kill switch ON" in out and "Kill switch OFF" in out


def test_verdict_policy_end_to_end_allows_masked_text(mini_repo, tmp_path):
    from verdict.policy import VerdictPolicy
    repo, s = mini_repo
    case = make_pr_case(s)
    policy = VerdictPolicy(case, stop_file=str(tmp_path / "STOP"), sandbox_enabled=True)
    v = run_case(case, ScriptedLLM(fn=pr_model), judge=Judge(repo), policy=policy, traces_dir=str(tmp_path))
    results = apply_actions(v, case, policy, FileOutbox(str(tmp_path / "ob")))
    assert all(r["allowed"] for r in results), results
    assert any(f.category.value == "claim_false" and f.verdict.value == "proven" for f in v.findings)
