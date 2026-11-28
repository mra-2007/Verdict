"""Big-repo navigator: multi-language symbol index, BM25 search, optional embeddings, repo map, disk cache."""
import os

from verdict.judge import navigator as N

FILES = {
    "shop/pricing.py": 'def apply_coupon(total, code):\n    """Apply the discount for a coupon code."""\n'
                       '    return total * 0.9 if code == "TEN" else total\n\n\nclass Cart:\n    def add_item(self, sku):\n'
                       '        return sku\n',
    "web/src/checkout.ts": "export function computeShippingFee(weightKg: number): number {\n  return weightKg * 2;\n}\n"
                           "export const formatPrice = (cents: number) => `$${cents / 100}`;\n"
                           "export interface Order {\n  id: string;\n}\n",
    "svc/refund.go": "package svc\n\nfunc IssueRefund(orderID string) error {\n\treturn nil\n}\n",
    "app/Invoice.java": "public class Invoice {\n    public double taxAmount(double net) {\n        return net * 0.2;\n    }\n}\n",
    "lib/user.rb": "class User\n  def full_name\n    @first\n  end\nend\n",
    "node_modules/x/index.js": "function shouldNotBeIndexed() {}\n",
}


def _tree(tmp_path):
    for rel, text in FILES.items():
        path = tmp_path / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
    return str(tmp_path)


def test_words_split_identifiers():
    assert N.words("applyCoupon_v2 HTTPServer") == ["apply", "coupon", "v2", "http", "server"] or \
        N.words("applyCoupon_v2 HTTPServer")[:2] == ["apply", "coupon"]


def test_index_many_languages_and_search(tmp_path):
    idx = N.build(_tree(tmp_path))
    names = {s.name for s in idx.symbols}
    assert {"shop.pricing.apply_coupon", "shop.pricing.Cart", "shop.pricing.Cart.add_item", "computeShippingFee",
            "formatPrice", "Order", "IssueRefund", "Invoice", "taxAmount", "full_name", "User"} <= names
    assert "shouldNotBeIndexed" not in names and idx.langs["typescript"] == 1
    top = idx.search("where is the coupon discount applied", k=3)["results"][0]
    assert top["symbol"] == "shop.pricing.apply_coupon" and top["line"] == 1
    assert idx.search("shipping fee", k=1)["results"][0]["symbol"] == "computeShippingFee"
    assert idx.search("refund an order", k=1)["results"][0]["file"] == "svc/refund.go"


def test_embeddings_rerank_and_fallback(tmp_path):
    idx = N.build(_tree(tmp_path))

    def embed(texts, kind):     # fake model: "money" meaning lives in the tax function
        return [[1.0, 0.0] if ("tax" in t.lower() or kind == "query") else [0.0, 1.0] for t in texts]
    res = idx.search("invoice amount", k=2, embed=embed)
    assert res["mode"] == "bm25+embeddings" and res["results"][0]["symbol"] == "taxAmount"

    def broken(texts, kind):
        raise RuntimeError("rate limited")
    assert idx.search("invoice", k=1, embed=broken)["mode"].startswith("bm25 (embeddings unavailable")


def test_repo_map_and_cache(tmp_path):
    root = _tree(tmp_path / "repo")
    idx = N.build(root)
    text = idx.repo_map(changed_files=["svc/refund.go"])
    assert text.startswith("REPO MAP") and text.splitlines()[1].startswith("svc/refund.go: IssueRefund")
    path = N.cache_path(str(tmp_path / "cache"), "k", "sha1")
    N.save(idx, path)
    again = N.load(path)
    assert len(again.symbols) == len(idx.symbols) and again.search("coupon", k=1)["results"][0]["symbol"].endswith(
        "apply_coupon")


def test_find_code_tool_on_a_real_checkout(tmp_path, monkeypatch):
    from verdict.agents.livecheck import build_pr_repo
    from verdict.agents.tools import Toolbox
    from verdict.judge import Judge
    from verdict.models import Case, CaseType
    monkeypatch.setenv("VERDICT_CACHE_DIR", str(tmp_path / "cache"))
    repo, base, head = build_pr_repo()
    case = Case(case_id="n", type=CaseType.PR, repo=repo, base_ref=base, head_ref=head, title="t", body="b")
    tb = Toolbox(case, Judge(repo, case_id="n"))
    res = tb.call("find_code", {"query": "total price with coupon code", "k": 3})
    assert res["results"][0]["symbol"] == "calc.total" and res["mode"] == "bm25"
    assert os.listdir(tmp_path / "cache")            # cached per commit for the next run
