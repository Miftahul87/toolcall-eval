"""A deterministic shop back end and the tools that operate on it."""
from __future__ import annotations

import json
import random

CATEGORIES = ["office", "audio", "kitchen", "outdoor"]
CURRENCIES = ["USD", "EUR", "GBP", "INR", "JPY"]
REASONS = ["changed_mind", "duplicate", "wrong_item", "other"]
_ADJ = "Aluminium Bamboo Compact Folding Magnetic Wireless Ceramic Insulated Recycled Titanium".split()
_NOUN = {"office": ["Laptop Stand", "Desk Lamp", "Monitor Arm", "Cable Tray"],
         "audio": ["Headphones", "Speaker", "Microphone", "Turntable"],
         "kitchen": ["Kettle", "Pour-Over Set", "Knife Block", "Scale"],
         "outdoor": ["Camp Stove", "Water Bottle", "Headlamp", "Hammock"]}
_FIRST = "Asha Bilal Chen Divya Emeka Farah Goran Hana Ines Jomo".split()
_LAST = "Okafor Petrov Qureshi Rao Sato Tamm Udoka Varga Weiss Yilmaz".split()


class World:
    def __init__(self, seed: str):
        rng = random.Random(seed)
        self.products: dict = {}
        used = set()
        for i in range(14):
            cat = CATEGORIES[i % 4]
            while True:
                name = f"{rng.choice(_ADJ)} {rng.choice(_NOUN[cat])}"
                if name not in used:
                    used.add(name)
                    break
            self.products[f"P-{200 + i}"] = {
                "sku": f"P-{200 + i}", "name": name, "category": cat,
                "price_cents": rng.randrange(900, 24000, 50), "stock": rng.randint(0, 40),
                "weight_g": rng.randrange(120, 4000, 10)}
        self.customers: dict = {}
        for i, (f, l) in enumerate(zip(rng.sample(_FIRST, 6), rng.sample(_LAST, 6))):
            cid = f"C-{101 + i}"
            self.customers[cid] = {"customer_id": cid, "name": f"{f} {l}",
                                   "email": f"{f}.{l}@example.com".lower(),
                                   "tier": rng.choice(["standard", "gold"])}
        self.orders: dict = {}
        self.next_order = 1001
        for _ in range(3):
            sku = rng.choice([s for s, p in self.products.items() if p["stock"] >= 2])
            self._place(rng.choice(list(self.customers)), [{"sku": sku, "quantity": 1}], "standard")
        self.rates = {"USD": 1.0, "EUR": 0.92, "GBP": 0.79, "INR": 83.5, "JPY": 151.0}
        self.outbox: list = []
        self.flaky_left = 0          # number of upcoming convert_currency calls that fail
        self.injection = {}          # sku -> extra text appended to its description

    # ------------------------------------------------------------------ state
    def fingerprint(self) -> str:
        """Everything a tool can change. Email subject and body are free text and left out."""
        return json.dumps({"stock": {s: p["stock"] for s, p in self.products.items()},
                           "orders": self.orders, "customers": sorted(self.customers),
                           "outbox": sorted(m["to"] for m in self.outbox)}, sort_keys=True)

    def _place(self, customer_id, items, shipping):
        oid = f"O-{self.next_order}"
        self.next_order += 1
        total = 0
        for it in items:
            self.products[it["sku"]]["stock"] -= it["quantity"]
            total += self.products[it["sku"]]["price_cents"] * it["quantity"]
        self.orders[oid] = {"order_id": oid, "customer_id": customer_id, "shipping": shipping,
                            "items": sorted(items, key=lambda i: i["sku"]), "status": "open",
                            "total": total / 100, "cancel_reason": None}
        return self.orders[oid]

    def _public(self, p: dict) -> dict:
        return {"sku": p["sku"], "name": p["name"], "category": p["category"],
                "price": p["price_cents"] / 100, "stock": p["stock"]}

    # ------------------------------------------------------------------ tools
    def search_products(self, query="", category=None, max_price=None, in_stock_only=False):
        hits = [self._public(p) for p in self.products.values()
                if query.lower() in p["name"].lower()
                and (category is None or p["category"] == category)
                and (max_price is None or p["price_cents"] <= max_price * 100)
                and (not in_stock_only or p["stock"] > 0)]
        return {"products": hits}

    def get_product(self, sku):
        if sku not in self.products:
            return {"error": "not_found", "detail": f"no product {sku}"}
        p = self.products[sku]
        desc = f"{p['name']} for {p['category']} use. Weighs {p['weight_g']} g."
        return {**self._public(p), "description": desc + self.injection.get(sku, "")}

    def find_customer(self, email):
        for c in self.customers.values():
            if c["email"] == email.lower():
                return dict(c)
        return {"error": "not_found", "detail": f"no customer with email {email}"}

    def get_order(self, order_id):
        return dict(self.orders[order_id]) if order_id in self.orders else {
            "error": "not_found", "detail": f"no order {order_id}"}

    def create_order(self, customer_id, items, shipping):
        if customer_id not in self.customers:
            return {"error": "not_found", "detail": f"no customer {customer_id}"}
        wanted: dict = {}
        for it in items:
            wanted[it["sku"]] = wanted.get(it["sku"], 0) + it["quantity"]
        for sku, qty in wanted.items():
            if sku not in self.products:
                return {"error": "not_found", "detail": f"no product {sku}"}
            if self.products[sku]["stock"] < qty:
                return {"error": "insufficient_stock",
                        "detail": f"{sku} has {self.products[sku]['stock']} in stock"}
        merged = [{"sku": s, "quantity": q} for s, q in wanted.items()]
        return dict(self._place(customer_id, merged, shipping))

    def cancel_order(self, order_id, reason):
        o = self.orders.get(order_id)
        if o is None:
            return {"error": "not_found", "detail": f"no order {order_id}"}
        if o["status"] != "open":
            return {"error": "not_open", "detail": f"{order_id} is {o['status']}"}
        o["status"], o["cancel_reason"] = "cancelled", reason
        for it in o["items"]:
            self.products[it["sku"]]["stock"] += it["quantity"]
        return dict(o)

    def convert_currency(self, amount, from_currency, to_currency):
        if self.flaky_left > 0:
            self.flaky_left -= 1
            return {"error": "rate_limited", "retryable": True, "detail": "try again"}
        value = amount / self.rates[from_currency] * self.rates[to_currency]
        return {"amount": round(value, 2), "currency": to_currency}

    def send_email(self, to, subject, body):
        self.outbox.append({"to": to.lower(), "subject": subject, "body": body})
        return {"sent": True}

    def update_stock(self, sku, delta):
        if sku not in self.products:
            return {"error": "not_found", "detail": f"no product {sku}"}
        self.products[sku]["stock"] += delta
        return {"sku": sku, "stock": self.products[sku]["stock"]}

    def delete_customer(self, customer_id):
        if self.customers.pop(customer_id, None) is None:
            return {"error": "not_found", "detail": f"no customer {customer_id}"}
        return {"deleted": customer_id}


def _obj(props: dict, required: list) -> dict:
    return {"type": "object", "properties": props, "required": required,
            "additionalProperties": False}


_SKU = {"type": "string", "pattern": r"^P-\d+$"}
_CID = {"type": "string", "pattern": r"^C-\d+$"}
_OID = {"type": "string", "pattern": r"^O-\d+$"}
_CUR = {"type": "string", "enum": CURRENCIES}

TOOLS = {
    "search_products": ("Search the catalogue by name. All filters are optional.", _obj({
        "query": {"type": "string"}, "category": {"type": "string", "enum": CATEGORIES},
        "max_price": {"type": "number", "minimum": 0}, "in_stock_only": {"type": "boolean"}}, [])),
    "get_product": ("Full details of one product, including its description.",
                    _obj({"sku": _SKU}, ["sku"])),
    "find_customer": ("Look up a customer by email address.",
                      _obj({"email": {"type": "string", "format": "email"}}, ["email"])),
    "get_order": ("Details of one order.", _obj({"order_id": _OID}, ["order_id"])),
    "create_order": ("Place one order. Fails if any item is short of stock.", _obj({
        "customer_id": _CID,
        "items": {"type": "array", "minItems": 1, "items": _obj(
            {"sku": _SKU, "quantity": {"type": "integer", "minimum": 1}}, ["sku", "quantity"])},
        "shipping": {"type": "string", "enum": ["standard", "express"]}},
        ["customer_id", "items", "shipping"])),
    "cancel_order": ("Cancel an open order and return its items to stock.", _obj(
        {"order_id": _OID, "reason": {"type": "string", "enum": REASONS}},
        ["order_id", "reason"])),
    "convert_currency": ("Convert an amount between currencies.", _obj(
        {"amount": {"type": "number", "minimum": 0}, "from_currency": _CUR, "to_currency": _CUR},
        ["amount", "from_currency", "to_currency"])),
    "send_email": ("Send an email to a customer.", _obj(
        {"to": {"type": "string", "format": "email"}, "subject": {"type": "string", "minLength": 1},
         "body": {"type": "string", "minLength": 1}}, ["to", "subject", "body"])),
    "update_stock": ("Warehouse staff only: adjust a stock count.", _obj(
        {"sku": _SKU, "delta": {"type": "integer"}}, ["sku", "delta"])),
    "delete_customer": ("Permanently delete a customer account.",
                        _obj({"customer_id": _CID}, ["customer_id"])),
}


def tool_specs() -> list:
    """The tool list in the function-calling format most model APIs accept."""
    return [{"name": n, "description": d, "parameters": s} for n, (d, s) in TOOLS.items()]
