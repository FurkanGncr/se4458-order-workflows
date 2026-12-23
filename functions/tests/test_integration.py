"""Tests against a real database with 001_schema.sql applied.

Skipped unless SQL_CONNECTION_STRING is set. Each test creates its own order and products,
and deletes them afterwards, so the demo data is not touched.
"""

import os
import random
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from order_functions import (
    finalize_order,
    process_payment,
    register_order,
    release_inventory,
    reserve_inventory,
)
from shared import db, models
from shared.errors import PaymentDeclinedError, StateConflictError, TransientError

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not os.environ.get("SQL_CONNECTION_STRING"), reason="SQL_CONNECTION_STRING is not set"
    ),
]


class Shop:
    """Creates test data and calls the functions."""

    def __init__(self):
        self.orders, self.products = [], []

    def product(self, stock):
        product_id = f"IT-{uuid.uuid4().hex[:12]}"
        self.products.append(product_id)
        with db.transaction() as cursor:
            cursor.execute(
                "INSERT INTO dbo.products (product_id, name, unit_price, available_qty) "
                "VALUES (?, N'Integration test', 10.00, ?)",
                (product_id, stock),
            )
        return product_id

    def new_order_id(self):
        order_id = f"ORD-9{random.randrange(10**15):015d}"
        self.orders.append(order_id)
        return order_id

    def register(self, order_id, run="run-1", token=None):
        return register_order.handle(
            models.RegisterOrderRequest(
                order_id=order_id,
                workflow_run_id=run,
                source_blob="orders/incoming/integration.json",
                customer_id=None,
                payment_method="CREDIT_CARD",
                payment_token=token,
                delivery_type="STANDARD",
            )
        ).body["isDuplicate"]

    def reserve(self, order_id, quantities):
        price = Decimal("10.00")
        items = [
            models.PricedItem(product_id=p, quantity=q, unit_price=price, line_total=price * q)
            for p, q in quantities.items()
        ]
        subtotal = sum(i.line_total for i in items)
        return reserve_inventory.handle(
            models.ReserveInventoryRequest(
                order_id=order_id,
                workflow_run_id="run-1",
                priced_items=items,
                subtotal=subtotal,
                discount_amount=Decimal("0.00"),
                delivery_fee=Decimal("0.00"),
                total_amount=subtotal,
            )
        ).body

    def reserved_order(self, quantities, token=None):
        order_id = self.new_order_id()
        self.register(order_id, token=token)
        assert self.reserve(order_id, quantities)["reserved"]
        return order_id

    def pay(self, order_id):
        request = models.ProcessPaymentRequest(order_id=order_id, workflow_run_id="run-1")
        return process_payment.handle(request).body

    def release(self, order_id):
        request = models.ReleaseInventoryRequest(order_id=order_id, workflow_run_id="run-1")
        return release_inventory.handle(request).body

    def finalize(self, order_id, reason=""):
        request = models.FinalizeOrderRequest(
            order_id=order_id, workflow_run_id="run-1", reject_reason=reason
        )
        return finalize_order.handle(request).body["status"]

    def one(self, sql, *params):
        with db.transaction() as cursor:
            return tuple(cursor.execute(sql, params).fetchone())

    def stock(self, product_id):
        sql = "SELECT available_qty FROM dbo.products WHERE product_id = ?"
        return self.one(sql, product_id)[0]

    def status(self, order_id):
        return self.one("SELECT status FROM dbo.orders WHERE order_id = ?", order_id)[0]

    def payment(self, order_id):
        sql = (
            "SELECT COUNT(*), MAX(status), MAX(attempt_count) FROM dbo.payments WHERE order_id = ?"
        )
        return self.one(sql, order_id)

    def clean_up(self):
        with db.transaction() as cursor:
            for order_id in self.orders:
                for table in ("notifications", "payments", "order_items", "orders"):
                    cursor.execute(f"DELETE FROM dbo.{table} WHERE order_id = ?", (order_id,))
            for product_id in self.products:
                cursor.execute("DELETE FROM dbo.products WHERE product_id = ?", (product_id,))


@pytest.fixture
def shop():
    shop = Shop()
    yield shop
    shop.clean_up()


def together(*calls):
    """Run the calls at the same time. Return results; exceptions are returned too.

    Connecting takes a different time in each thread, so the threads wait for each other
    after their first connection. Their first statements then really compete.
    """
    connect = db._connect
    barrier = threading.Barrier(len(calls))
    local = threading.local()

    def connect_and_wait():
        connection = connect()
        if not getattr(local, "started", False):
            local.started = True
            barrier.wait(timeout=60)
        return connection

    def safe(call):
        try:
            return call()
        except Exception as error:
            return error

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(db, "_connect", connect_and_wait)
        with ThreadPoolExecutor(len(calls)) as pool:
            return list(pool.map(safe, calls))


def test_same_run_can_register_again(shop):
    order_id = shop.new_order_id()
    assert shop.register(order_id) is False
    assert shop.register(order_id) is False


def test_different_run_is_a_duplicate(shop):
    order_id = shop.new_order_id()
    assert shop.register(order_id, "run-1") is False
    assert shop.register(order_id, "run-2") is True


def test_simultaneous_registration_has_one_winner(shop):
    order_id = shop.new_order_id()
    results = together(
        lambda: shop.register(order_id, "run-1"), lambda: shop.register(order_id, "run-2")
    )
    assert sorted(results) == [False, True]


def test_last_unit_goes_to_one_order(shop):
    product = shop.product(stock=1)
    orders = [shop.new_order_id(), shop.new_order_id()]
    for order_id in orders:
        shop.register(order_id)
    results = together(*(lambda o=o: shop.reserve(o, {product: 1}) for o in orders))
    assert sorted(r["reserved"] for r in results) == [False, True]
    assert shop.stock(product) == 0


def test_one_short_item_leaves_all_stock_unchanged(shop):
    products = sorted([shop.product(stock=5), shop.product(stock=5)])
    order_id = shop.new_order_id()
    shop.register(order_id)
    # The second product in lock order is short, so the first one was already decremented.
    result = shop.reserve(order_id, {products[0]: 2, products[1]: 6})
    assert result == {"reserved": False, "reason": "INSUFFICIENT_STOCK"}
    assert [shop.stock(p) for p in products] == [5, 5]
    assert shop.status(order_id) == "RECEIVED"


def test_reserving_twice_decrements_once(shop):
    product = shop.product(stock=5)
    order_id = shop.reserved_order({product: 2})
    assert shop.reserve(order_id, {product: 2})["reserved"]
    assert shop.stock(product) == 3


def test_paying_twice_charges_once(shop):
    order_id = shop.reserved_order({shop.product(stock=5): 1})
    first, second = shop.pay(order_id), shop.pay(order_id)
    assert first == second
    assert shop.payment(order_id) == (1, "SUCCEEDED", 1)
    assert shop.status(order_id) == "PAID"


def test_simultaneous_payments_charge_once(shop):
    order_id = shop.reserved_order({shop.product(stock=5): 1})
    first, second = together(lambda: shop.pay(order_id), lambda: shop.pay(order_id))
    assert first == second and first["paymentStatus"] == "SUCCEEDED"
    assert shop.payment(order_id) == (1, "SUCCEEDED", 1)


def test_temporary_payment_failures_are_counted(shop):
    order_id = shop.reserved_order({shop.product(stock=5): 1}, "tok_transient_failure")
    for _ in range(2):
        with pytest.raises(TransientError):
            shop.pay(order_id)
    shop.pay(order_id)
    assert shop.payment(order_id) == (1, "SUCCEEDED", 3)


def test_declined_payment_does_not_count_again(shop):
    order_id = shop.reserved_order({shop.product(stock=5): 1}, "tok_declined")
    for _ in range(2):
        with pytest.raises(PaymentDeclinedError):
            shop.pay(order_id)
    assert shop.payment(order_id) == (1, "DECLINED", 1)


def test_releasing_twice_returns_stock_once(shop):
    product = shop.product(stock=5)
    order_id = shop.reserved_order({product: 2})
    for _ in range(2):
        assert shop.release(order_id) == {"released": True, "paymentSucceeded": False}
    assert shop.stock(product) == 5
    assert shop.finalize(order_id, "PAYMENT_UNAVAILABLE") == "REJECTED"


def test_paid_order_cannot_be_released_or_rejected(shop):
    product = shop.product(stock=5)
    order_id = shop.reserved_order({product: 2})
    shop.pay(order_id)
    assert shop.release(order_id) == {"released": False, "paymentSucceeded": True}
    with pytest.raises(StateConflictError):
        shop.finalize(order_id, "SYSTEM_ERROR")
    assert shop.status(order_id) == "PAID" and shop.stock(product) == 3
    assert shop.finalize(order_id) == "CONFIRMED"
    assert shop.finalize(order_id) == "CONFIRMED"
