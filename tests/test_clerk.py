import pytest
from verdict.clerk import record_precedent, recall_precedent


@pytest.fixture(autouse=True)
def isolated_db(tmp_path, monkeypatch):
    monkeypatch.setenv(
        "VERDICT_MEMORY_DB",
        str(tmp_path / "memory.sqlite3")
    )


def store(repo="demo/shopcart",
          signature="test_payment_retry",
          ref="commit-1"):
    record_precedent(
        repo, signature, "flaky",
        "Historical timing failure",
        11, 9, ref
    )


def test_empty_memory():
    assert recall_precedent("demo/shopcart", "retry") == []


def test_exact_match():
    store()
    result = recall_precedent(
        "demo/shopcart", "test_payment_retry"
    )
    assert result[0]["similarity"] == 1.0


def test_related_signature():
    store()
    result = recall_precedent(
        "demo/shopcart", "test_payment_retry_limit"
    )
    assert len(result) == 1
    assert result[0]["classification"] == "flaky"


def test_repository_isolation():
    store()
    assert recall_precedent(
        "other/repo", "payment_retry"
    ) == []


def test_unrelated_signature():
    store()
    assert recall_precedent(
        "demo/shopcart", "discount_coupon"
    ) == []


def test_failure_rate():
    store()
    result = recall_precedent("demo/shopcart", "retry")
    assert result[0]["failure_rate"] == 0.45


def test_historical_only():
    store()
    result = recall_precedent("demo/shopcart", "retry")
    assert result[0]["historical_only"] is True


def test_duplicate_prevention():
    store()
    store()
    assert len(recall_precedent(
        "demo/shopcart", "retry"
    )) == 1


def test_top_three_limit():
    for i in range(5):
        store(ref=f"commit-{i}")

    assert len(recall_precedent(
        "demo/shopcart", "retry"
    )) == 3


def test_invalid_counts():
    with pytest.raises(ValueError):
        record_precedent(
            "demo/shopcart", "retry",
            "flaky", "Invalid counts",
            -1, 5, "commit-1"
        )
