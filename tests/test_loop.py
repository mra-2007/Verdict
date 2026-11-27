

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
