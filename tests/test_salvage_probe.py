"""Found by the real-bug benchmark (cookiecutter 2): an agent's own test passed on the old code and failed on the
PR, 3 runs of 3, but its finding cited other evidence and stayed inconclusive. The proof must never be lost."""
import os

from verdict.agents.facts import build_finding
from verdict.agents.livecheck import _commit, _git
from verdict.agents.runner import CaseRunner
from verdict.interfaces import ListTrace, ScriptedLLM
from verdict.judge import Judge
from verdict.models import Case, CaseType, FindingVerdict as V

HOOKS_OLD = "def find_hooks(names):\n    return [n for n in names if n.endswith('.py')]\n"
HOOKS_NEW = "def find_hooks(names):\n    for n in names:\n        if n.endswith('.py'):\n            return n\n"
PROBE = ("from hooks import find_hooks\n\n\ndef test_all_hooks_found():\n"
         "    assert find_hooks(['a.py', 'b.py']) == ['a.py', 'b.py']\n")


def _case(tmp_path, body):
    repo = str(tmp_path / "proj")
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    base = _commit(repo, {"hooks.py": HOOKS_OLD, "tests/test_hooks.py":
                          "from hooks import find_hooks\n\n\ndef test_one():\n    assert find_hooks(['a.py'])\n",
                          "pyproject.toml": "[tool.pytest.ini_options]\npythonpath=['.']\n"}, "base")
    head = _commit(repo, {"hooks.py": HOOKS_NEW}, "refactor: simplify hooks.py")
    case = Case(case_id="salvage", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head, pr_number=1,
                title="refactor: simplify hooks.py", body=body)
    r = CaseRunner(case, ScriptedLLM([]), judge=Judge(repo), trace=ListTrace(), traces_dir=str(tmp_path))
    r.toolbox.call("write_test", {"content": PROBE})
    ev = r.toolbox.call("compare_before_after", {"test": "probe:P1"})
    assert ev["result"]["transition"] == "pass->fail"
    # the agent's finding cites only the (harmless) API diff, like the live run did
    api = r.toolbox.call("api_diff", {})
    r.raw_findings = [{"category": "claim_false", "title": "PR claim 'No behaviour change' is false",
                       "evidence_ids": [api["evidence_id"]]}]
    return r, ev


def test_an_uncited_probe_that_passes_before_and_fails_after_proves_the_change(tmp_path):
    r, ev = _case(tmp_path, "Small cleanup. No behaviour change.")
    raws = r._salvage_experiments()
    probe = [x for x in raws if x["category"] == "undeclared_behaviour_change"]
    assert len(probe) == 1 and probe[0]["evidence_ids"] == [ev["evidence_id"]]
    f = build_finding(probe[0], "F1", r.toolbox, r.case)
    assert f.verdict == V.PROVEN


def test_only_when_the_pr_says_nothing_changes(tmp_path):
    r, _ = _case(tmp_path, "Return the first hook only (intended behaviour change).")
    assert not [x for x in r._salvage_experiments() if x["category"] == "undeclared_behaviour_change"]


def test_surviving_planted_bugs_never_prove_a_no_behaviour_change_claim_false(tmp_path):
    from verdict.models import FindingCategory as C
    from verdict.agents.facts import decide
    r, _ = _case(tmp_path, "Small cleanup. No behaviour change.")
    m = r.toolbox.evidence(r.toolbox.call("mutate", {"max_mutants": 4})["evidence_id"])
    m.result["survived"] = 1                                   # whatever mutation testing found
    behaviour = decide(C.CLAIM_FALSE, [m], {"title": "PR claim 'No behaviour change' is false"}, r.case)[0]
    tests = decide(C.CLAIM_FALSE, [m], {"title": "PR claim 'adds tests for every case' is false"}, r.case)[0]
    assert behaviour != V.PROVEN and tests == V.PROVEN
