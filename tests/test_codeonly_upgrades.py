"""Code-only upgrades found by the real-bug benchmark's development set (judged on the held-out set):
tests named tests_*.py, calls with a non-literal default, iterators compared by what they yield, and recorded
inputs varied one argument at a time (test amplification)."""
import os

from verdict.agents.livecheck import _commit, _git
from verdict.judge import Judge
from verdict.judge import shadow as SH

OLD = ("def tenumerate(iterable, start=0, cls=list):\n    return enumerate(cls(iterable), start)\n\n\n"
       "def shout(word):\n    return word.upper()\n")
NEW = ("def tenumerate(iterable, start=0, cls=list):\n    return enumerate(cls(iterable))\n\n\n"
       "def shout(word):\n    return word.upper()\n")
TESTS = ("from contrib import tenumerate\n\n\ndef test_pairs():\n"
         "    assert list(tenumerate(['a', 'b'])) == [(0, 'a'), (1, 'b')]\n")


def _repo(tmp_path, tests_name="tests/tests_contrib.py"):
    repo = str(tmp_path / "lib")
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    base = _commit(repo, {"contrib.py": OLD, tests_name: TESTS}, "base")
    head = _commit(repo, {"contrib.py": NEW}, "refactor: simplify contrib.py")
    return repo, base, head


def test_tests_named_tests_star_are_found_when_pytest_collects_nothing(tmp_path):
    repo, base, _ = _repo(tmp_path)
    ev = Judge(repo).run_tests(base)
    assert ev.result["passed"] == 1                       # pytest's default pattern would run nothing here


def test_an_iterator_is_compared_by_what_it_yields(tmp_path):
    repo, base, head = _repo(tmp_path)
    ev = Judge(repo).check_contracts(base, head, [{"call": "tenumerate(['a'], 5)", "expect": "same_as_base"}])
    row = ev.result["contracts"][0]
    assert row["base"] == "returned [(5, 'a')]" and row["head"] == "returned [(0, 'a')]" and row["changed"]


def test_shadow_replay_records_calls_with_a_default_object_and_amplifies_them(tmp_path):
    repo, base, head = _repo(tmp_path)
    ev = Judge(repo).shadow_replay(base, head)
    assert ev.result["recorded"]["contrib.tenumerate"] >= 1      # cls=list (an object) left at its default
    assert ev.result["changed"] >= 1                             # start=0 -> 1 or -1: the new code ignores start
    assert any("tenumerate(" in d["call"] for d in ev.result["differences"])


def test_mutants_stay_near_the_recorded_value():
    assert SH._mutants("3") == ["4", "2", "0"]
    assert SH._mutants("'pip'") == ["'PIP'", "'pip-X_9'", "''"]
    assert SH._mutants("[1, 2]") == ["[]", "[1, 1]", "[2, 1]"]
    assert SH._mutants("None") == []


def test_constants_inside_a_changed_function_become_fallback_inputs(tmp_path):
    """Generic inputs ('', 0, 'a') never contain an ANSI code; the function's own constant does."""
    from verdict.judge import contracts as K
    from verdict.judge.adapters.python import function_constants
    repo = str(tmp_path / "t")
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    old = ('def trim(data):\n    """Cut colours."""\n    data = str(data)\n'
           '    return data if data.endswith("\\x1b[0m") else data + "!"\n')
    new = ('def trim(data):\n    """Cut colours."""\n    data = str(data)\n'
           '    return data + "\\x1b[0m" if "\\x1b[" in data else data + "!"\n')
    base = _commit(repo, {"ansi.py": old}, "base")
    head = _commit(repo, {"ansi.py": new}, "refactor")
    seeds = function_constants(repo, "ansi", "trim")
    assert "'\\x1b[0m'" in seeds and "'Cut colours.'" not in seeds        # the docstring is not an input
    fns = [("ansi", "trim", 1)]
    plain = Judge(repo).check_contracts(base, head, K.fallback_contracts(fns), source="t", limit=36)
    mined = Judge(repo).check_contracts(base, head, K.fallback_contracts(fns, seeds={"ansi.trim": seeds}),
                                        source="t", limit=36)
    assert not plain.result["changed"] and mined.result["changed"]


def test_a_result_that_moves_between_runs_is_never_a_behaviour_change(tmp_path):
    """Code-chosen inputs now become findings: a random or time-based result must not look like a change."""
    from verdict.judge import contracts as K
    repo = str(tmp_path / "r")
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    old = "import random\n\n\ndef token(n):\n    return random.random() + n\n"
    new = "import random\n\n\ndef token(n):\n    value = random.random()\n    return value + n\n"
    base = _commit(repo, {"tok.py": old}, "base")
    head = _commit(repo, {"tok.py": new}, "refactor")
    calls = K.fallback_contracts([("tok", "token", 1)])
    agent = Judge(repo).check_contracts(base, head, calls, source="agent", limit=36)   # AI-written: changed rows re-run
    strict = Judge(repo).check_contracts(base, head, calls, source="t", limit=36, stable=True)
    for ev in (agent, strict):
        assert not ev.result["changed"]
        assert any(r.get("nondeterministic") for r in ev.result["contracts"])


def test_a_real_change_still_counts_after_the_rerun(tmp_path):
    """The re-run must not hide a deterministic change (the held-out youtube-dl 1 control was a random function)."""
    repo = str(tmp_path / "r")
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    base = _commit(repo, {"m.py": "def f(n):\n    return n + 1\n"}, "base")
    head = _commit(repo, {"m.py": "def f(n):\n    return n + 2\n"}, "bug")
    ev = Judge(repo).check_contracts(base, head, [{"call": "m.f(1)", "expect": "same_as_base"}], source="agent")
    assert ev.result["changed"]
    assert not any(r.get("nondeterministic") for r in ev.result["contracts"])


def test_near_tests_pick_files_that_import_the_changed_module(tmp_path):
    from verdict.judge.judge import _near_tests
    (tmp_path / "pkg").mkdir()
    (tmp_path / "pkg" / "utils.py").write_text("def f():\n    return 1\n")
    (tmp_path / "test").mkdir()
    (tmp_path / "test" / "test_utils.py").write_text("from pkg.utils import f\n")
    (tmp_path / "test" / "test_other.py").write_text("from pkg import utils\n")
    (tmp_path / "test" / "test_unrelated.py").write_text("import os\n")
    near = _near_tests(str(tmp_path), ["pkg/utils.py"])
    assert near[0] == "test/test_utils.py"
    assert "test/test_other.py" in near and "test/test_unrelated.py" not in near
    assert _near_tests(str(tmp_path), ["test/test_utils.py"]) == []


def test_node_id_maps_junit_ids_to_pytest_nodes(tmp_path):
    from verdict.judge.judge import _node_id
    (tmp_path / "pkg" / "tests").mkdir(parents=True)
    (tmp_path / "pkg" / "tests" / "tests_x.py").write_text("")
    assert _node_id(str(tmp_path), "pkg.tests.tests_x::test_a") == "pkg/tests/tests_x.py::test_a"
    assert _node_id(str(tmp_path), "pkg.tests.tests_x.TestC::test_b[1]") == "pkg/tests/tests_x.py::TestC::test_b[1]"
    assert _node_id(str(tmp_path), "::pkg.tests.tests_x") is None
    assert _node_id(str(tmp_path), "missing.mod::test_a") is None
