"""Shadow replay: real inputs from the project's own tests, replayed on the new code (code only)."""
import os
import subprocess

from verdict.judge import Judge
from verdict.judge import shadow as SH

BASE = "def fee(amount):\n    return round(amount * 0.029 + 0.3, 2)\n\n\ndef label(x):\n    return str(x)\n"
HEAD = "def fee(amount):\n    return amount * 0.03 + 0.3\n\n\ndef label(x):\n    return 'v' + str(x)\n"
TESTS = ("from pay import fee\n\n\ndef test_fee_small():\n    assert fee(0) == 0.3\n\n\n"
         "def test_fee_typical():\n    assert fee(19.99) > 0\n\n\ndef test_fee_big():\n    assert fee(100) > 3\n")


def _git(repo, *a):
    return subprocess.run(["git", "-C", repo, *a], capture_output=True, text=True, check=True).stdout.strip()


def _repo(tmp_path):
    repo = str(tmp_path / "pay")
    os.makedirs(os.path.join(repo, "tests"))
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "config", "user.email", "t@t")
    _git(repo, "config", "user.name", "t")
    for rel, text in {"pay.py": BASE, "tests/test_pay.py": TESTS,
                      "pyproject.toml": "[tool.pytest.ini_options]\npythonpath=['.']\n"}.items():
        with open(os.path.join(repo, rel), "w") as fh:
            fh.write(text)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-qm", "base")
    base = _git(repo, "rev-parse", "HEAD")
    with open(os.path.join(repo, "pay.py"), "w") as fh:
        fh.write(HEAD)
    _git(repo, "commit", "-qam", "tidy fee")
    return repo, base, _git(repo, "rev-parse", "HEAD")


def test_shadow_replay_finds_changes_with_real_inputs_and_explains_them(tmp_path):
    repo, base, head = _repo(tmp_path)
    j = Judge(repo, case_id="sh")
    ev = j.shadow_replay(base, head)
    r = ev.result
    assert ev.valid and r["recorded"] == {"pay.fee": 3, "pay.label": 0}
    assert r["untested"] == ["pay.label"]                  # changed, but no existing test calls it
    assert r["replayed"] == 3 and r["changed"] >= 2
    assert "returns at most 2 decimals" in r["rules"]["pay.fee"]
    assert any("returns at most 2 decimals" in d["rules_broken"] for d in r["differences"])
    proof = j.evidence[r["contracts_evidence"]]
    assert proof.inputs["source"] == "shadow replay" and any(x["changed"] for x in proof.result["contracts"])


def test_rules_and_calls_helpers():
    rows = [{"ran": True, "base": "returned 0.3"}, {"ran": True, "base": "returned 0.88"},
            {"ran": True, "base": "returned 3.2"}]
    assert SH.learn_rules(rows) == ["never raises", "never returns a negative number", "returns at most 2 decimals",
                                    "always returns float"]
    assert SH.broken_rule("returns at most 2 decimals", "returned 3.3000000000000003")
    assert SH.broken_rule("never raises", "raised ZeroDivisionError")
    assert SH.calls_from({"m.f": [{"args": ["1", "[2]"], "kwargs": {"k": "'x'"}}]}) == [("m.f", "f(1, [2], k='x')")]
