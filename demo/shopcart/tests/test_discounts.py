import pytest
from discounts import percentage_discount, apply_coupon


def test_percentage_discount():
    assert percentage_discount(100, 10) == 90


def test_zero_discount():
    assert percentage_discount(100, 0) == 100


def test_full_discount():
    assert percentage_discount(100, 100) == 0


def test_invalid_discount():
    with pytest.raises(ValueError):
        percentage_discount(100, 110)


def test_coupon_save10():
    assert apply_coupon(150, "SAVE10") == 135


def test_coupon_save20():
    assert apply_coupon(250, "SAVE20") == 200


def test_coupon_below_threshold():
    assert apply_coupon(50, "SAVE10") == 50


def test_unknown_coupon():
    assert apply_coupon(100, "UNKNOWN") == 100
