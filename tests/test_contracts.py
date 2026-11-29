"""Contracts: AI writes one-line calls, code runs them on base and head."""
import pytest

from verdict.judge import contracts as K
from verdict.judge.judge import Judge


def test_parse_accepts_literals_only():
    c = K.parse({"call": "calc.total([1.0, 2], code='TEN')", "expect": "equals:2.7"})
    assert (c.module, c.func, c.args_src, c.kwargs_src) == ("calc", "total", ["[1.0, 2]"], {"code": "'TEN'"})
    for bad in ("total(__import__('os'))", "total(x)", "lambda: 1", "total(*a)", "f(1)(2)"):
        with pytest.raises(K.ContractError):
            K.parse({"call": bad})
    with pytest.raises(K.ContractError):
        K.parse({"call": "total([])", "expect": "whatever"})


def test_same_treats_int_and_float_as_equal():
    assert K.same({"status": "ok", "value": "0"}, {"status": "ok", "value": "0.0"})
    assert not K.same({"status": "ok", "value": "1.01"}, {"status": "ok", "value": "1.0"})


@pytest.fixture
def pr_repo():
    from verdict.agents.livecheck import build_pr_repo
    return build_pr_repo()


def test_contracts_prove_false_fix_and_hidden_change(pr_repo):
    repo, base, head = pr_repo
    ev = Judge(repo).check_contracts(base, head, [
        {"call": "average([])", "expect": "no_error"},
        {"call": "total([1.006])", "expect": "same_as_base"},
        {"call": "total([60], code='TEN')", "expect": "equals:54.0"}])
    assert ev.valid
    assert ev.result["broken_on_head"] == ["average([])"]
    assert ev.result["changed"] == ["total([1.006])"]
    assert ev.result["fixed_by_pr"] == ["total([60], code='TEN')"]


def test_contracts_cannot_call_outside_the_repo(pr_repo):
    repo, base, head = pr_repo
    ev = Judge(repo).check_contracts(base, head, [{"call": "os.system('echo hi')"},
                                                  {"call": "subprocess.run(['ls'])"}])
    assert not ev.valid and len(ev.inputs["rejected"]) == 2


def test_no_ai_run_still_finds_all_planted_problems(tmp_path, monkeypatch):
    """Model does nothing: guaranteed Nemesis is dispatched (and fails), the labelled fallback proves the
    false fix claim and the rounding change."""
    import json
    from verdict.agents.livecheck import run_scenario
    from verdict.interfaces import ScriptedLLM
    monkeypatch.chdir(tmp_path)
    run_scenario("pr", ScriptedLLM(fn=lambda m, t: {"finish": {"summary": "-", "findings": []}}), case_id="nofx")
    events = [json.loads(line) for line in open(tmp_path / "traces" / "nofx.jsonl")]
    assert any(e["type"] == "dispatch" and e["data"].get("guaranteed") for e in events)
    found = [e["data"] for e in events if e["type"] == "finding" and e["data"].get("verdict") == "proven"]
    facts = " ".join(f["fact"] for f in found)
    assert any(f["category"] == "claim_false" and "average([])" in f["fact"] for f in found)
    assert "total([1.006])" in facts and "1.01" in facts
    assert all(f["source_agent"] in ("fallback", "baseline") for f in found)


def test_salvage_reports_agent_contract_when_agent_died(pr_repo):
    from verdict.agents.runner import CaseRunner
    from verdict.agents.tools import Toolbox
    from verdict.interfaces import ListTrace
    from verdict.models import Case
    repo, base, head = pr_repo
    j = Judge(repo)
    case = Case(case_id="s1", type="pr", repo=repo, base_ref=base, head_ref=head)
    r = CaseRunner.__new__(CaseRunner)
    r.case, r.trace, r.raw_findings = case, ListTrace(), []
    r.toolbox = Toolbox(case, judge=j, trace=r.trace)
    r.toolbox.call("check_contracts", {"contracts": [{"call": "total([1.006])"}]})
    raws = r._salvage()
    assert len(raws) == 1 and raws[0]["category"] == "undeclared_behaviour_change"


def test_trace_writer_fresh_keeps_old_run(tmp_path):
    from verdict.models import TraceEvent, TraceType
    from verdict.trace import TraceWriter
    p = tmp_path / "c.jsonl"
    TraceWriter(p).emit(TraceEvent(case_id="c", actor="x", type=TraceType.ERROR, data={}))
    TraceWriter(p, fresh=True).emit(TraceEvent(case_id="c", actor="y", type=TraceType.ERROR, data={}))
    assert len(p.read_text().splitlines()) == 1 and (tmp_path / "c.prev.jsonl").exists()


def test_attack_council_ideas_are_run_by_code(tmp_path, monkeypatch):
    """Council members propose calls; code runs the union; a change found by the council is reported even if
    Nemesis itself does nothing, and the code fallback is not needed."""
    import json
    from verdict.agents.livecheck import run_scenario
    from verdict.interfaces import ScriptedLLM
    monkeypatch.chdir(tmp_path)

    def model(messages, tier):
        if tier == "council":
            return {"contracts": [{"call": "total([1.006])"}, {"call": "total([2])"}, {"call": "os.system('x')"}],
                    "why": "rounding"}
        return {"finish": {"summary": "-", "findings": []}}

    run_scenario("pr", ScriptedLLM(fn=model), case_id="council")
    events = [json.loads(line) for line in open(tmp_path / "traces" / "council.jsonl")]
    assert any(e["actor"] == "council" and e["type"] == "dispatch" for e in events)
    ev = [e["data"] for e in events if e["type"] == "evidence" and e["data"].get("kind") == "check_contracts"]
    council = [d for d in ev if d["inputs"].get("source") == "attack council"]
    assert council and council[0]["result"]["changed"] == ["total([1.006])"]
    assert any("only module-level functions" in r for r in council[0]["inputs"]["rejected"])  # os.system refused
    assert not any(d["inputs"].get("source", "").startswith("fallback") and "calc.total(" in json.dumps(d["inputs"])
                   for d in ev)      # the behaviour fallback was not needed
    found = [e["data"] for e in events if e["type"] == "finding" and e["data"].get("category")
             == "undeclared_behaviour_change" and e["data"].get("verdict") == "proven"]
    assert any("attack council" in f["fact"] and "1.006" in f["fact"] for f in found)


def test_dedupe_merges_same_problem_in_other_words():
    from verdict.agents.facts import dedupe
    from verdict.models import Finding, FindingCategory as C, FindingVerdict as V
    def f(i, cat, title, verdict=V.PROVEN, fact="x"):
        return Finding(finding_id=f"F{i}", category=cat, verdict=verdict, title=title, fact=f"{fact} {i}",
                       evidence_ids=[f"E{i}"])
    out = dedupe([
        f(1, C.UNDECLARED_BEHAVIOUR_CHANGE, "total() rounding behavior changed from round() to floor()",
          fact="Public API signature changed"),
        f(2, C.UNDECLARED_BEHAVIOUR_CHANGE, "Rounding behavior changed from round() to math.floor() - total([0.005])",
          fact="`total([0.005])` -> CHANGED"),
        f(3, C.UNDECLARED_BEHAVIOUR_CHANGE, "API breaking change: total() parameter renamed from coupon_code to code"),
        f(4, C.CLAIM_FALSE, "average() no longer crashes on empty cart", verdict=V.INCONCLUSIVE),
        f(5, C.CLAIM_FALSE, "PR claim 'average() no longer crashes on empty cart' is false"),
        f(6, C.CLAIM_FALSE, "No breaking changes"),
    ])
    titles = [x.title for x in out]
    assert len(out) == 4
    assert any("total([0.005])" in t for t in titles)            # contract-proven version kept
    assert "No breaking changes" in titles and any("renamed" in t for t in titles)
    kept = next(x for x in out if x.category == C.CLAIM_FALSE and "crashes" in x.title)
    assert kept.verdict == V.PROVEN and set(kept.evidence_ids) == {"E4", "E5"}


def test_dedupe_same_culprit_short_and_full_sha():
    from verdict.agents.facts import dedupe
    from verdict.models import Finding, FindingCategory as C, FindingVerdict as V
    a = Finding(finding_id="F1", category=C.CULPRIT_COMMIT, verdict=V.PROVEN, evidence_ids=["E7"],
                title="Commit fcfe14e7eada0cd8442ac242f50b220b85ce7f01 introduced the bug", fact="Bisect ... fcfe14e")
    b = Finding(finding_id="F2", category=C.CULPRIT_COMMIT, verdict=V.INCONCLUSIVE, evidence_ids=["E3"],
                title='fcfe14e ("perf: simplify average") introduced the regression', fact="suite pass")
    out = dedupe([a, b])
    assert len(out) == 1 and out[0].verdict == V.PROVEN


def test_mock_replay_maps_recorded_commit_ids(tmp_path):
    import json
    from verdict.models_llm.client import MockReplayClient
    rec = tmp_path / "r.jsonl"
    old = "fcfe14e7eada0cd8442ac242f50b220b85ce7f01"
    rec.write_text(json.dumps({"meta": "commits", "commits": {"perf: simplify average": old}}) + "\n" +
                   json.dumps({"tier": "strong", "prompt_sha256": "x", "model": "m",
                               "text": f'{{"tool": "bisect", "args": {{"bad": "{old}"}}, "note": "{old[:7]}"}}'}) + "\n")
    c = MockReplayClient(str(rec))
    new = "7897b18" + "0" * 33
    c.set_commits({"perf: simplify average": new})
    out = c.complete([{"role": "user", "content": "q"}]).text
    assert new in out and old not in out and "fcfe14e" not in out and len(c.items) == 1


def test_policy_ignores_empty_path():
    from verdict.models import Case
    from verdict.policy import VerdictPolicy
    p = VerdictPolicy(Case(case_id="c", type="build_failure", repo="/r", head_ref="HEAD"), sandbox_enabled=True)
    assert p.check_tool("build_doctor", "get_diff", {"path": ""}).allowed
    assert p.check_tool("build_doctor", "get_diff", {"path": None}).allowed
    assert not p.check_tool("build_doctor", "read_file", {"path": "../etc/passwd"}).allowed


def test_fuzzing_finds_and_shrinks_hidden_change(pr_repo):
    """The AI only describes the input shape; code tries 200 inputs and shrinks the difference."""
    repo, base, head = pr_repo
    j = Judge(repo)
    contracts = [{"call": "total(lists(floats(0, 100, decimals=3), max_size=4))", "expect": "same_as_base"},
                 {"call": "average(lists(ints(0, 50), max_size=3))", "expect": "no_error"}]
    ev = j.check_contracts(base, head, contracts)
    rows = {r["fuzz"]["template"]: r for r in ev.result["contracts"]}
    t = rows[contracts[0]["call"]]
    assert t["changed"] and t["fuzz"]["differing"] > 0 and len(t["call"]) <= len("total([1.375])")
    a = rows[contracts[1]["call"]]
    assert a["call"] == "average([])" and not a["holds_head"]
    again = j.check_contracts(base, head, contracts)          # seeded: a replay sees the same inputs
    assert [r["call"] for r in again.result["contracts"]] == [r["call"] for r in ev.result["contracts"]]


def test_fuzz_specs_are_validated():
    for bad in ("total(lists(os.system('x')))", "total(floats(10, 1))", "total(randint(1, 2))"):
        with pytest.raises(K.ContractError):
            K.parse({"call": bad})
    with pytest.raises(K.ContractError):
        K.parse({"call": "total(lists(ints(0, 5)))", "expect": "equals:3"})
    c = K.parse({"call": "total(lists(floats(0, 1)), code=one_of('TEN', None))", "runs": 9999})
    assert c.fuzz and c.runs == 300


def test_proven_contracts_become_verified_tests_and_one_liners(tmp_path, monkeypatch):
    """Proof -> protection: a proven claim_false and a proven behaviour change become pytest tests that code ran
    (bug test fail->fail, regression test pass->fail) plus commands anyone can run."""
    import json
    from verdict.agents.livecheck import run_scenario
    from verdict.interfaces import ScriptedLLM
    monkeypatch.chdir(tmp_path)

    def model(messages, tier):
        if tier == "council":
            return {"contracts": [{"call": "total([1.006])"}], "why": "rounding"}
        return {"finish": {"summary": "-", "findings": []}}

    run_scenario("pr", ScriptedLLM(fn=model), case_id="prot")
    events = [json.loads(line) for line in open(tmp_path / "traces" / "prot.jsonl")]
    regs = [e["data"] for e in events if e["type"] == "tool_call" and e["data"].get("tool") == "regression_test"]
    kinds = {r["kind"]: r["transition"] for r in regs}
    assert kinds.get("regression") == "pass->fail" and kinds.get("bug") == "fail->fail"
    comment = (tmp_path / "outbox" / "prot" / "01-comment.md").read_text()
    assert 'python -c "from calc import average; print(repr(average([])))"' in comment
    pr = json.loads((tmp_path / "outbox" / "prot" / "03-draft-pr.json").read_text())
    body = json.dumps(pr)
    assert "assert total([1.006]) == 1.01" in body
    assert "fails on the changed code" in body and "fails on this PR" not in body  # a fix PR is not the broken code


def test_honesty_ledger_tracks_author_across_prs(tmp_path, monkeypatch):
    """Second PR by the same author on the same project: the comment shows the proven track record."""
    import json
    from verdict.agents.livecheck import run_scenario
    from verdict.interfaces import OfflineLLM
    monkeypatch.chdir(tmp_path)
    run_scenario("pr", OfflineLLM(), case_id="first")
    run_scenario("pr", OfflineLLM(), case_id="second")
    comment = (tmp_path / "outbox" / "second" / "01-comment.md").read_text()
    assert "Track record of `ai-coding-agent[bot]`" in comment and "1 earlier PR" in comment
    labels = json.loads((tmp_path / "outbox" / "second" / "02-labels.json").read_text())
    assert "verdict:author-poor-track-record" in labels


def test_claim_false_from_still_raising_contract(pr_repo):
    """Seen live: the agent wrote average([]) 'raises ZeroDivisionError' (holds on head) for a PR that claims to
    fix that crash. That proves the claim false."""
    from verdict.agents.facts import decide
    from verdict.models import Case, FindingCategory as C, FindingVerdict as V
    repo, base, head = pr_repo
    ev = Judge(repo).check_contracts(base, head, [{"call": "average([])", "expect": "raises:ZeroDivisionError"}])
    case = Case(case_id="c", type="pr", repo=repo, base_ref=base, head_ref=head, title="Fix empty-cart crash",
                body="Fixes #1: average() no longer crashes.", meta={"linked_issue": {
                    "body": "average([]) crashes with ZeroDivisionError"}})
    verdict, fact = decide(C.CLAIM_FALSE, [ev], {"title": "average() no longer crashes"}, case)
    assert verdict == V.PROVEN and "still raises ZeroDivisionError" in fact


def test_claim_no_behaviour_change_is_false_when_a_contract_changes(pr_repo):
    """Seen live on the JS demo: 'No behaviour change.' plus a CHANGED contract row is a proven false claim."""
    from verdict.agents.facts import decide
    from verdict.models import Case, FindingCategory as C, FindingVerdict as V
    repo, base, head = pr_repo
    ev = Judge(repo).check_contracts(base, head, [{"call": "total([0.005])", "expect": "same_as_base"}])
    case = Case(case_id="c", type="pr", repo=repo, base_ref=base, head_ref=head, title="refactor: tidy totals",
                body="Small refactor. No behaviour change.")
    verdict, fact = decide(C.CLAIM_FALSE, [ev], {"title": "PR claim 'No behaviour change' is false"}, case)
    assert verdict == V.PROVEN and "does not change" in fact
