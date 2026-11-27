import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "src"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))   # trap_harness/ lives at the repo root

GIT_ENV = {**os.environ, "GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t.invalid",
           "GIT_COMMITTER_NAME": "t", "GIT_COMMITTER_EMAIL": "t@t.invalid"}

CALC_V1 = '''import math


def average(xs):
    if not xs:
        return 0
    return sum(xs) / len(xs)


def total(prices, coupon_code=None):
    value = sum(prices)
    if coupon_code == "TEN" and value >= 50:
        value = value * 0.9
    return round(value, 2)
'''

CALC_V3 = CALC_V1.replace("    if not xs:\n        return 0\n", "").replace(
    "return round(value, 2)", "return math.floor(value * 100) / 100")

CALC_V4 = CALC_V3.replace("def total(prices, coupon_code=None):", "def total(prices, code=None):").replace(
    'if coupon_code == "TEN"', 'if code == "TEN"')

TESTS = '''from calc import average, total


def test_average_basic():
    assert average([2, 4]) == 3


def test_average_empty():
    assert average([]) == 0


def test_total_coupon():
    assert total([60], coupon_code="TEN") == 54.0
'''


def _git(repo, *args):
    subprocess.run(["git", "-C", repo, *args], check=True, capture_output=True, env=GIT_ENV)


def _commit(repo, files, msg):
    for path, content in files.items():
        full = os.path.join(repo, path)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as fh:
            fh.write(content)
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", msg)
    return subprocess.run(["git", "-C", repo, "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()


@pytest.fixture
def mini_repo(tmp_path):
    """main: c1 good -> c2 harmless -> c3 bug (empty average crashes, rounding changed) -> c4 API rename.
    feature: f1 (from c1) lowers the coupon threshold with no new tests."""
    repo = str(tmp_path / "shop")
    os.makedirs(repo)
    _git(repo, "init", "-q", "-b", "main")
    shas = {}
    shas["c1"] = _commit(repo, {"calc.py": CALC_V1, "tests/test_calc.py": TESTS,
                                "pyproject.toml": "[tool.pytest.ini_options]\npythonpath=['.']\n"}, "initial")
    shas["c2"] = _commit(repo, {"README.md": "shop\n"}, "docs: readme")
    shas["c3"] = _commit(repo, {"calc.py": CALC_V3}, "perf: simplify average and rounding")
    shas["c4"] = _commit(repo, {"calc.py": CALC_V4}, "refactor: rename coupon arg")
    _git(repo, "checkout", "-q", "-b", "feature", shas["c1"])
    shas["f1"] = _commit(repo, {"calc.py": CALC_V1.replace("value >= 50", "value >= 40")}, "feat: lower coupon threshold")
    _git(repo, "checkout", "-q", "main")
    return repo, shas


@pytest.fixture(autouse=True)
def _isolated_memory(tmp_path, monkeypatch):
    """Clerk memory goes to a temp DB in tests."""
    monkeypatch.setenv("VERDICT_MEMORY_DB", str(tmp_path / "memory.sqlite3"))
