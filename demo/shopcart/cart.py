class Cart:
    def __init__(self):
        self.items = []

    def add(self, name, price, qty=1):
        if price < 0 or qty <= 0:
            raise ValueError("Invalid price or quantity")
        self.items.append({
            "name": name,
            "price": price,
            "qty": qty
        })

    def remove(self, name):
        self.items = [
            item for item in self.items
            if item["name"] != name
        ]

    def line_total(self, item):
        return item["price"] * item["qty"]

    def total(self):
        return round(sum(
            self.line_total(item)
            for item in self.items
        ), 2)

    def average_price(self):
        quantity = sum(
            item["qty"] for item in self.items
        )
        return self.total() / quantity
