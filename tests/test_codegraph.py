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
