import os
from verdict.interfaces import ListTrace
from verdict.judge import Judge
from verdict.judge.anticheat import check_patch
from verdict.models import TraceType


def test_compare_detects_regression(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    ev = j.compare_before_after("tests/test_calc.py::test_average_empty", s["c1"], s["c3"])
    assert ev.valid and ev.result["transition"] == "pass->fail" and ev.result["stable"]
    assert ev.result["stable_runs"] == 3


def test_probe_detects_undeclared_rounding_change(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    pid = j.write_test("from calc import total\n\ndef test_round_half():\n    assert total([0.125]) == 0.12 or total([0.125]) == 0.13\n\ndef test_round_up():\n    assert total([1.006]) == 1.01\n")
    ev = j.compare_before_after(f"probe:{pid}", s["c1"], s["c3"])
    assert ev.result["transition"] == "pass->fail" and ev.valid


def test_bad_probe_is_invalid(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    pid = j.write_test("import does_not_exist\n\ndef test_x():\n    assert True\n")
    ev = j.compare_before_after(f"probe:{pid}", s["c1"], s["c3"])
    assert not ev.valid


def test_rerun_finds_flaky(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    pid = j.write_test(
        "import os\n\ndef test_flip():\n    p='.flip'\n    n=int(open(p).read()) if os.path.exists(p) else 0\n"
        "    open(p,'w').write(str(n+1))\n    assert n % 2 == 0\n")
    ev = j.rerun(f"probe:{pid}", s["c1"], n=4)
    assert ev.result["flaky"] and ev.result["passes"] == 2


def test_bisect_finds_culprit(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    ev = j.bisect("tests/test_calc.py::test_average_empty", s["c1"], s["c4"])
    assert ev.valid and ev.result["first_bad"] == s["c3"]


def test_mutation_finds_weak_spot(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    ev = j.mutate(s["c1"], files_lines={"calc.py": [12]})   # coupon threshold line
    assert ev.valid
    outcomes = {m["replacement"]: m["outcome"] for m in ev.result["mutants"]}
    assert outcomes.get(">") == "survived"          # >= -> > not caught (no test at exactly 50)


def test_verify_patch_and_anticheat(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    good = ("--- a/calc.py\n+++ b/calc.py\n@@ -4,2 +4,4 @@\n def average(xs):\n+    if not xs:\n+        return 0\n"
            "     return sum(xs) / len(xs)\n")
    ev = j.verify_patch(good, s["c3"], "tests/test_calc.py::test_average_empty")
    assert ev.result["applied"] and ev.result["target"] == "pass"
    cheat = "diff --git a/tests/test_calc.py b/tests/test_calc.py\ndeleted file mode 100644\n--- a/tests/test_calc.py\n+++ /dev/null\n"
    assert check_patch(cheat)
    assert not j.verify_patch(cheat, s["c3"]).valid


def test_verify_revert(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    ev = j.verify_revert(s["c3"], s["c3"], "tests/test_calc.py::test_average_empty")
    assert ev.result["revert_fixes"]


def test_api_diff_and_old_tests(mini_repo):
    repo, s = mini_repo
    trace = ListTrace()
    j = Judge(repo, trace=trace, case_id="t")
    api = j.api_diff(s["c3"], s["c4"])
    assert api.result["breaking"] and "calc.total" in api.result["changed"]
    old = j.run_old_tests_on_new(s["c3"], s["c4"])
    assert any("test_total_coupon" in f for f in old.result["failing"])
    assert len(trace.of_type(TraceType.EVIDENCE)) == 2


def test_verify_patch_accepts_p0_diffs(mini_repo):
    repo, s = mini_repo
    j = Judge(repo)
    p0 = ("--- calc.py\n+++ calc.py\n@@ -4,2 +4,4 @@\n def average(xs):\n+    if not xs:\n+        return 0\n"
          "     return sum(xs) / len(xs)")
    ev = j.verify_patch(p0, s["c3"], "tests/test_calc.py::test_average_empty")
    assert ev.result["applied"] and ev.result["verified"]


def test_old_tests_already_failing_on_base_are_not_blamed_on_the_change(mini_repo):
    """Found by the real-bug benchmark: a test that already fails on the old code (broken environment, flaky,
    or an earlier bug) was reported as 'existing tests fail on the new code'. Only base-passing tests count."""
    repo, s = mini_repo
    old = Judge(repo).run_old_tests_on_new(s["c3"], s["c4"])     # c3 already crashes on an empty average
    failing, before = old.result["failing"], old.result["already_failing_on_base"]
    assert any("test_total_coupon" in f for f in failing)        # passes on c3, fails on c4: the change did it
    assert any("test_average_empty" in f for f in before)        # fails on c3 already: not counted
    assert not any("test_average_empty" in f for f in failing)


def test_a_test_module_that_no_longer_loads_still_counts(tmp_path):
    import subprocess
    repo = str(tmp_path / "r")
    run = lambda *a: subprocess.run(["git", "-C", repo, *a], check=True, capture_output=True, text=True).stdout.strip()
    os.makedirs(os.path.join(repo, "tests"))
    run("init", "-q", "-b", "main")
    files = {"pyproject.toml": "[tool.pytest.ini_options]\npythonpath=['.']\n",
             "mod.py": "def double(x):\n    return 2 * x\n",
             "tests/test_mod.py": "from mod import double\n\n\ndef test_double():\n    assert double(2) == 4\n"}
    for rel, text in files.items():
        open(os.path.join(repo, rel), "w").write(text)
    run("add", "-A")
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")
    base = run("rev-parse", "HEAD")
    open(os.path.join(repo, "mod.py"), "w").write("def twice(x):\n    return 2 * x\n")   # renamed: the import breaks
    run("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "refactor")
    ev = Judge(repo).run_old_tests_on_new(base, run("rev-parse", "HEAD"))
    assert ev.result["failing"] and not ev.result["already_failing_on_base"]


def test_a_new_memory_address_is_not_a_behaviour_change():
    """Found by the real-bug benchmark: `<enumerate object at 0x7f..>` on base and head (different addresses)
    was reported as CHANGED, so a function returning an object looked changed on every run."""
    from verdict.judge.contracts import same
    a = {"status": "ok", "value": "<enumerate object at 0x7f7778e4ddf0>"}
    b = {"status": "ok", "value": "<enumerate object at 0x7fb335a59df0>"}
    assert same(a, b)
    assert not same(a, {"status": "ok", "value": "<zip object at 0x7fb335a59df0>"})
    assert not same({"status": "ok", "value": "[3.33]"}, {"status": "ok", "value": "[3.34]"})
