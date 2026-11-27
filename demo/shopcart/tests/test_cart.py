import pytest
from cart import Cart


def test_empty_cart_total():
    assert Cart().total() == 0


def test_add_item():
    cart = Cart()
    cart.add("Book", 100)
    assert len(cart.items) == 1


def test_single_item_total():
    cart = Cart()
    cart.add("Book", 100)
    assert cart.total() == 100


def test_multiple_quantities():
    cart = Cart()
    cart.add("Book", 100, 3)
    assert cart.total() == 300


def test_multiple_items():
    cart = Cart()
    cart.add("Book", 100)
    cart.add("Pen", 20, 2)
    assert cart.total() == 140


def test_remove_item():
    cart = Cart()
    cart.add("Book", 100)
    cart.remove("Book")
    assert cart.total() == 0


def test_remove_missing_item():
    cart = Cart()
    cart.remove("Unknown")
    assert cart.items == []


def test_negative_price():
    with pytest.raises(ValueError):
        Cart().add("Book", -10)


def test_invalid_quantity():
    with pytest.raises(ValueError):
        Cart().add("Book", 100, 0)


def test_average_price():
    cart = Cart()
    cart.add("Book", 100, 2)
    cart.add("Pen", 40)
    assert cart.average_price() == 80
