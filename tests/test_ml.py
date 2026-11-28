"""ML hints: decision tree for CI logs, logistic regression for PR risk, KNN memory. Hints, never facts."""
from verdict import ml
from verdict.ml import data
from verdict.ml.knn import TfidfKNN
from verdict.ml.logreg import LogisticRegression
from verdict.ml.tree import DecisionTree, ci_features


def test_tree_leave_one_out_accuracy():
    ok = 0
    for i, (log, label) in enumerate(data.CI_LOGS):
        train = [x for j, x in enumerate(data.CI_LOGS) if j != i]
        t = DecisionTree(5, 1).fit([ci_features(l) for l, _ in train], [l for _, l in train])
        ok += t.predict_explain(ci_features(log))[0] == label
    assert ok / len(data.CI_LOGS) >= 0.75          # measured 31/37 (84%)


def test_tree_explains_timezone_failure():
    log = "[ci] env: CI=true TZ=Pacific/Fiji\nFAIL formats date\nExpected: \"2026-05-01\"\nReceived: \"2026-05-02\""
    hint = ml.ci_log_hint(log)
    assert hint["guess"] == "environment_dependent_failure" and "date_mismatch = yes" in hint["rule_path"]
    assert "hint only" in hint["note"]


def test_logreg_leave_one_out_and_factors():
    ok = 0
    for i, (m, label) in enumerate(data.PR_EXAMPLES):
        train = [x for j, x in enumerate(data.PR_EXAMPLES) if j != i]
        model = LogisticRegression(data.PR_FEATURES).fit([data.pr_vector(a) for a, _ in train], [b for _, b in train])
        ok += (model.predict_explain(data.pr_vector(m))[0] >= 0.5) == label
    assert ok / len(data.PR_EXAMPLES) >= 0.8       # measured 28/31 (90%)
    risky = ml.pr_risk({"lines_added": 12, "code_files": 1, "test_files_changed": 0, "install_script_added": True,
                        "dependency_files_changed": ["package.json"], "author_looks_automated": True})
    safe = ml.pr_risk({"lines_added": 4, "docs_only": True})
    assert risky["risk"] > 60 > safe["risk"] and any("install_script" in f for f in risky["top_factors"])


def test_knn_finds_paraphrased_failure():
    idx = TfidfKNN(["tests/test_calc.py::test_average_empty ZeroDivisionError",
                    "test_payment_retry flaky timeout", "docs build failed"])
    best, score = idx.query("average of empty cart raises ZeroDivisionError")[0]
    assert best == 0 and score > 0.2
