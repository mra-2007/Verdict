"""Code graph: who calls what, blast radius of a change, related tests."""
from verdict.judge import codegraph


def _repo(tmp_path):
    files = {
        "shop/__init__.py": "",
        "shop/calc.py": "def total(prices, code=None):\n    return round(sum(prices), 2)\n\n\ndef unused():\n    return 1\n",
        "shop/api.py": "from .calc import total\n\n\ndef checkout(cart):\n    return {'total': total(cart)}\n",
        "shop/web.py": "from shop import api\n\n\nclass Handler:\n    def post(self, cart):\n        return self.render(api.checkout(cart))\n\n    def render(self, x):\n        return x\n",
        "tests/test_api.py": "from shop.api import checkout\n\n\ndef test_checkout():\n    assert checkout([1])['total'] == 1\n",
    }
    for path, text in files.items():
        p = tmp_path / path
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    return codegraph.build(str(tmp_path))


def test_callers_and_blast_radius(tmp_path):
    g = _repo(tmp_path)
    assert g.resolve("total") == ["shop.calc.total"]
    callers = {c["function"]: c["distance"] for c in g.callers("shop.calc.total", 3)}
    assert callers["shop.api.checkout"] == 1 and callers["shop.web.Handler.post"] == 2
    assert g.related_tests("shop.calc.total") == ["tests.test_api.test_checkout"]
    imp = g.impact(["shop.calc.total"])
    assert [c["function"] for c in imp["callers"]][:2] == ["shop.api.checkout", "shop.web.Handler.post"]
    assert imp["tests"] == ["tests.test_api.test_checkout"]
    assert g.functions_at("shop/calc.py", [2]) == ["shop.calc.total"]
    assert "shop.web.Handler.render" in g.calls["shop.web.Handler.post"]          # self.method()


def test_pagerank_prefers_shared_code(tmp_path):
    g = _repo(tmp_path)
    r = g.rank()
    assert r["shop.calc.total"] > r["shop.calc.unused"]


def test_big_repo_runs_only_affected_test_files(tmp_path):
    """With many test files, 'the suite' in experiments becomes the test files the change can reach."""
    import subprocess
    from verdict.agents.runner import TEST_SCOPE_MIN_FILES, CaseRunner
    from verdict.agents.tools import Toolbox
    from verdict.interfaces import ListTrace
    from verdict.judge.judge import Judge
    from verdict.models import Case

    def git(*a):
        subprocess.run(["git", *a], cwd=tmp_path, check=True, capture_output=True)
    (tmp_path / "calc.py").write_text("def total(xs):\n    return sum(xs)\n")
    (tmp_path / "other.py").write_text("def name():\n    return 'x'\n")
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_calc.py").write_text("from calc import total\n\ndef test_total():\n    assert total([1]) == 1\n")
    for i in range(TEST_SCOPE_MIN_FILES):
        (tmp_path / "tests" / f"test_other_{i}.py").write_text("from other import name\n\ndef test_name():\n    assert name() == 'x'\n")
    (tmp_path / "pyproject.toml").write_text("[tool.pytest.ini_options]\npythonpath=['.']\n")
    git("init", "-q", "-b", "main"); git("-c", "user.email=a@b", "-c", "user.name=a", "add", "-A")
    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qm", "base")
    base = subprocess.run(["git", "rev-parse", "HEAD"], cwd=tmp_path, capture_output=True, text=True).stdout.strip()
    (tmp_path / "calc.py").write_text("def total(xs):\n    return round(sum(xs), 2)\n")
    git("-c", "user.email=a@b", "-c", "user.name=a", "commit", "-qam", "change")
    case = Case(case_id="big", type="pr", repo=str(tmp_path), base_ref=base, head_ref="HEAD")
    j = Judge(str(tmp_path))
    r = CaseRunner.__new__(CaseRunner)
    r.case, r.judge, r.trace = case, j, ListTrace()
    r.toolbox = Toolbox(case, judge=j, trace=r.trace)
    r._set_test_scope()
    assert j.test_scope == ["tests/test_calc.py"] and "1 of" in j.scope_note
    ev = j.run_old_tests_on_new(base, "HEAD")
    assert ev.result["ran"] == 1 and "affected test files" in ev.result["suite_scope"]
