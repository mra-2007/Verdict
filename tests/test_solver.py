"""Solver proof: CrossHair/Z3 finds an input where base and head differ; Verdict then runs it for real."""
import pytest

from verdict.agents.livecheck import build_pr_repo
from verdict.judge import Judge
from verdict.judge import solver as S

pytest.importorskip("crosshair")


def test_safe_type_whitelist():
    assert S.safe_type("list[float]") and S.safe_type("Optional[str]") and S.safe_type("dict[str, int] | None")
    assert S.safe_type("tuple[int, ...]")
    assert not S.safe_type("os.system('x')") and not S.safe_type("__import__('os')") and not S.safe_type("Path")
    assert not S.safe_type("") and not S.safe_type("int; import os")


def test_parse_and_call_from():
    out = ("Given: (prices=[-0.43005, 0.01], code='TEN'),\n  w.base : returns -0.3\n  w.head : returns -0.31\n")
    hit = S.parse(out)
    assert hit == {"args": "prices=[-0.43005, 0.01], code='TEN'", "base": "returns -0.3", "head": "returns -0.31"}
    params = [{"name": "prices", "annotation": None}, {"name": "code", "annotation": None}]
    assert S.call_from("total", hit["args"], params) == "total([-0.43005, 0.01], 'TEN')"
    assert S.parse("No differences found. (attempted 28 iterations)") is None


def test_solver_finds_and_confirms_the_rounding_change():
    repo, base, head = build_pr_repo()
    j = Judge(repo, case_id="s")
    ev = j.solver_diff(base, head, [{"func": "total", "types": {"prices": "list[float]", "code": "Optional[str]"}},
                                    {"func": "average"}])
    total, average = ev.result["results"]
    assert total["difference"] and total["confirmed"] and total["call"].startswith("total(")
    assert len(total["call"]) < 40                       # simplified to a readable input
    assert "needs simple types for: xs" in average["skipped"]
    proof = j.evidence[ev.result["contracts_evidence"]]
    assert proof.inputs["source"] == "solver" and proof.result["contracts"][0]["changed"]
