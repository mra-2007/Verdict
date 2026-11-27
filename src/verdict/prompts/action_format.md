RESPONSE FORMAT - reply with ONE JSON object and nothing else.
To use a tool:
{"reasoning": "<one or two sentences: why this step>", "hypothesis_id": "H1", "tool": "<tool name>", "args": {...}}
To add or re-score hypotheses (can be combined with a tool call by adding the key):
{"reasoning": "...", "update_hypotheses": {"add": [{"text": "...", "confidence": 0.5}], "update": [{"id": "H1", "confidence": 0.95, "evidence_ids": ["E2"]}]}}
To finish:
{"reasoning": "...", "finish": {"summary": "<2 sentences>", "findings": [
  {"category": "<category>", "title": "<short label, e.g. the claim or test>", "evidence_ids": ["E2"],
   "assessment": "<your interpretation>", "confidence": 0.8,
   "quote": "<optional exact short phrase from untrusted text, for injection_attempt / claims>",
   "source": "<optional: pr_body | issue_body | ci_log | diff | alert>",
   "expected_error": "<optional: error type the issue/alert describes, e.g. ZeroDivisionError>",
   "probe": "<optional: probe:P1 used as the test>"}]}}
Categories: claim_verified, claim_false, claim_unverifiable, undeclared_behaviour_change, weak_tests, flaky_test,
culprit_commit, dependency_break, infra_failure, injection_attempt, incident_cause, supply_chain_risk,
secret_exposure, environment_dependent_failure, real_bug.
Only report findings you checked. Findings without valid evidence are downgraded automatically.
