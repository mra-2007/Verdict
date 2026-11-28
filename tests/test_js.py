"""JavaScript / TypeScript proof engine: node --test runs, contracts (incl. fuzzing) on base and head, mutants."""
import shutil

import pytest

from verdict.agents.livecheck import build_js_pr_repo
from verdict.judge import Judge
from verdict.judge import contracts as K
from verdict.judge.adapters.js import JsAdapter, exported_functions, required_args

pytestmark = pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")


def test_literals_and_exports():
    assert K.js_to_py('total([1.5, null], {code: "TEN", ok: true})') == 'total([1.5, None], {\'code\': "TEN", \'ok\': True})'
    assert K.py_to_js("f([None], 'None', False)") == "f([null], 'None', false)"
    src = ("export function a(x, y = 1) {}\nexport const b = async (p) => p;\nfunction c(q) {}\n"
           "module.exports = { c };\nexports.d = function (z) {};\nexport { c as e };\n")
    assert exported_functions(src) == {"a": "x, y = 1", "b": "p", "d": "z", "c": "q", "e": "q"}
    assert required_args("prices, code = null") == 1 and required_args("a: number, b?: string, ...rest") == 1


def test_js_and_ts_contracts_with_fuzzing_on_base_and_head():
    repo, base, head = build_js_pr_repo()
    j = Judge(repo, case_id="js")
    assert isinstance(j.adapter, JsAdapter)
    assert {(m, f) for m, f, _ in j.changed_functions(base, head)} == {("src/cart.js", "total"), ("src/fees.ts", "fee")}
    ev = j.check_contracts(base, head, [
        {"call": "total([0.005])", "expect": "same_as_base"},
        {"call": "total([60], 'TEN')", "expect": "equals:54"},
        {"call": "fee(100)", "expect": "same_as_base"},                 # TypeScript, via type stripping
        {"call": "total([1, null])", "expect": "no_error"},
        {"call": "total(lists(floats(0, 100, decimals=3), max_size=3))", "expect": "same_as_base"},
        {"call": "total([1], code='TEN')", "expect": "no_error"},       # keyword args: rejected for JS
    ])
    rows = {r["call"]: r for r in ev.result["contracts"]}
    assert rows["total([0.005])"]["changed"] and rows["total([0.005])"]["head"] == "returned 0"
    assert rows["total([60], 'TEN')"]["holds_head"] and rows["fee(100)"]["changed"]
    assert rows["total([1, null])"]["holds_head"] and rows["total([1, null])"]["module"] == "src/cart.js"
    fz = next(r for r in ev.result["contracts"] if r.get("fuzz"))
    assert fz["changed"] and fz["fuzz"]["differing"] > 0
    assert any("positional arguments only" in x for x in ev.inputs["rejected"])


def test_node_tests_mutants_and_old_tests():
    repo, base, head = build_js_pr_repo()
    j = Judge(repo, case_id="js2")
    ev = j.run_old_tests_on_new(base, head)
    assert ev.valid and ev.result["status"] == "pass" and ev.result["ran"] == 3
    ev = j.mutate(head, base=base, max_mutants=6)
    assert ev.result["survived"] >= 1 and any("fees.ts" in s for s in ev.result["survivors"])
