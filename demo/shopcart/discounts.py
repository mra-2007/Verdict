def percentage_discount(total, percent):
    if not 0 <= percent <= 100:
        raise ValueError("Invalid discount")
    return round(total * (1 - percent / 100), 2)


def apply_coupon(total, code):
    if code == "SAVE10" and total >= 100:
        return percentage_discount(total, 10)

    if code == "SAVE20" and total >= 200:
        return percentage_discount(total, 20)

    return total
