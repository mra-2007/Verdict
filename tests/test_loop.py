

def test_backwards_probe_gets_pushback():
    """A claim_false 'proven' only by a probe that passes on the PR code is sent back."""
    from verdict.agents.loop import AgentLoop
    from verdict.models import Evidence, EvidenceKind

    class TB:
        def evidence(self, i):
            return {"E9": Evidence(evidence_id="E9", kind=EvidenceKind.COMPARE_BEFORE_AFTER, valid=True,
                                   inputs={"test": "probe:P1"}, result={"base": "pass", "head": "pass"})}.get(i)

    loop = AgentLoop.__new__(AgentLoop)
    loop.role = "polygraph"
    loop.d = type("D", (), {"toolbox": TB()})()
    out = type("O", (), {"tools_used": ["compare_before_after"]})()
    msg = loop._review_finish({"findings": [{"category": "claim_false", "title": "fixes #12",
                                             "evidence_ids": ["E9"]}]}, out)
    assert "wrong way" in msg


def test_probe_names_are_normalized():
    from verdict.agents.tools import normalize_probe
    probes = {"P1": "x", "P2": "y"}
    for t in ("probe P1", "P1", "probe_P1", "probe:p1", " probe:P1 "):
        assert normalize_probe(t, probes) == "probe:P1"
    assert normalize_probe("probe P9", probes) == "probe P9"
    assert normalize_probe("tests/test_calc.py::test_x", probes) == "tests/test_calc.py::test_x"


def test_normalize_action_shapes():
    from verdict.agents.loop import normalize_action
    a = normalize_action({"tool": "finish", "args": {"summary": "s", "findings": [{"category": "x"}]}})
    assert a["finish"]["summary"] == "s" and "tool" not in a
    a = normalize_action({"action": "functions.get_diff", "action_input": {}})
    assert a["tool"] == "get_diff" and a["args"] == {}
    a = normalize_action({"findings": [], "summary": "done"})
    assert a["finish"] == {"findings": [], "summary": "done"}
    a = normalize_action({"tool": "read_file", "args": "{\"path\": \"calc.py\"}"})
    assert a["args"] == {"path": "calc.py"}
