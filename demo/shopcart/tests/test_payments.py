import pytest
from unittest.mock import Mock
from payments import process_payment, PaymentError


def test_payment_success():
    charge = Mock(return_value="paid")
    assert process_payment(charge) == "paid"
    assert charge.call_count == 1


def test_payment_retry():
    charge = Mock(side_effect=[
        PaymentError("Temporary failure"),
        "paid"
    ])
    assert process_payment(charge) == "paid"
    assert charge.call_count == 2


def test_payment_retry_limit():
    charge = Mock(side_effect=PaymentError("Failed"))

    with pytest.raises(PaymentError):
        process_payment(charge, max_retries=3)

    assert charge.call_count == 4


def test_payment_zero_retries():
    charge = Mock(side_effect=PaymentError("Failed"))

    with pytest.raises(PaymentError):
        process_payment(charge, max_retries=0)

    assert charge.call_count == 1


def test_payment_invalid_retries():
    with pytest.raises(ValueError):
        process_payment(Mock(), max_retries=-1)


def test_payment_last_attempt_success():
    charge = Mock(side_effect=[
        PaymentError("Failed"),
        PaymentError("Failed"),
        PaymentError("Failed"),
        "paid"
    ])

    assert process_payment(charge, 3) == "paid"
    assert charge.call_count == 4


def test_payment_unexpected_error():
    charge = Mock(side_effect=RuntimeError("Unexpected"))

    with pytest.raises(RuntimeError):
        process_payment(charge)

    assert charge.call_count == 1
