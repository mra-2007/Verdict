class PaymentError(Exception):
    pass


def process_payment(charge, max_retries=3):
    if max_retries < 0:
        raise ValueError("Invalid retry limit")

    for attempt in range(max_retries + 1):
        try:
            return charge()
        except PaymentError:
            if attempt == max_retries:
                raise

    raise PaymentError("Payment failed")
