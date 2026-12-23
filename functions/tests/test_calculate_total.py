from decimal import Decimal

import pytest

from order_functions.calculate_total import compute_totals, round_money
from shared.models import OrderItem

SEED = {"P100": Decimal("25.00"), "P200": Decimal("80.00"), "P300": Decimal("320.00")}


def totals(quantities, delivery="STANDARD", prices=SEED):
    items = [OrderItem(product_id=p, quantity=q) for p, q in quantities.items()]
    return compute_totals(items, prices, delivery)


def total_for_price(price, delivery="STANDARD"):
    return totals({"X": 1}, delivery, {"X": Decimal(price)})


def test_t1_sample_order():
    result = totals({"P100": 2, "P200": 1}, "EXPRESS")
    assert result.subtotal == Decimal("130.00")
    assert result.discount_amount == 0
    assert result.delivery_fee == Decimal("15.00")
    assert result.total_amount == Decimal("145.00")


def test_t5_discounted_order():
    result = totals({"P100": 2, "P200": 1, "P300": 2})
    assert result.subtotal == Decimal("770.00")
    assert result.discount_amount == Decimal("77.00")
    assert result.total_amount == Decimal("693.00")
    assert [i.line_total for i in result.priced_items] == [50, 80, 640]


def test_exactly_500_gets_no_discount():
    assert total_for_price("500.00").total_amount == Decimal("500.00")


def test_500_01_gets_the_discount():
    result = total_for_price("500.01")
    assert result.discount_amount == Decimal("50.00")
    assert result.total_amount == Decimal("450.01")


def test_discount_is_rounded_half_up():
    # 10% of 500.05 is 50.005. Banker's rounding would give 50.00.
    assert total_for_price("500.05").discount_amount == Decimal("50.01")


@pytest.mark.parametrize(
    ("raw", "rounded"), [("1.004", "1.00"), ("1.005", "1.01"), ("1.015", "1.02"), ("1.025", "1.03")]
)
def test_round_money(raw, rounded):
    assert round_money(Decimal(raw)) == Decimal(rounded)


def test_express_fee_is_added_after_the_discount():
    result = total_for_price("600.00", "EXPRESS")
    assert result.discount_amount == Decimal("60.00")
    assert result.total_amount == Decimal("555.00")  # Not (600 + 15) * 0.9 = 553.50.


def test_express_fee_does_not_trigger_the_discount():
    result = total_for_price("490.00", "EXPRESS")
    assert result.discount_amount == 0
    assert result.total_amount == Decimal("505.00")
