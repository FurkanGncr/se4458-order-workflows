"""calculate-total: read prices, then apply the discount and the delivery fee."""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from shared import db
from shared.errors import StateConflictError
from shared.models import (
    CalculateTotalRequest,
    DeliveryType,
    OrderItem,
    PricedItem,
    Result,
    format_money,
)

DISCOUNT_THRESHOLD = Decimal("500.00")
DISCOUNT_RATE = Decimal("0.10")
EXPRESS_FEE = Decimal("15.00")


@dataclass(frozen=True)
class Totals:
    priced_items: list[PricedItem]
    subtotal: Decimal
    discount_amount: Decimal
    delivery_fee: Decimal
    total_amount: Decimal


def round_money(amount: Decimal) -> Decimal:
    return amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def compute_totals(
    items: list[OrderItem], prices: dict[str, Decimal], delivery_type: DeliveryType
) -> Totals:
    """Pure pricing rule (README, Business Assumptions, item 4)."""
    priced = [
        PricedItem(
            product_id=item.product_id,
            quantity=item.quantity,
            unit_price=prices[item.product_id],
            line_total=prices[item.product_id] * item.quantity,
        )
        for item in items
    ]
    subtotal = sum((item.line_total for item in priced), Decimal("0.00"))
    # Strictly above the threshold: exactly 500.00 gets no discount.
    has_discount = subtotal > DISCOUNT_THRESHOLD
    discount = round_money(subtotal * DISCOUNT_RATE) if has_discount else Decimal("0.00")
    # The fee is added after the discount, so it is never discounted.
    fee = EXPRESS_FEE if delivery_type == "EXPRESS" else Decimal("0.00")
    return Totals(priced, subtotal, discount, fee, subtotal - discount + fee)


def handle(request: CalculateTotalRequest) -> Result:
    ids = [item.product_id for item in request.items]
    with db.transaction() as cursor:
        # Only "?" placeholders are added to the statement; the values stay parameters.
        rows = cursor.execute(
            "SELECT product_id, unit_price FROM dbo.products "
            f"WHERE product_id IN ({', '.join('?' * len(ids))})",
            tuple(ids),
        ).fetchall()
    prices = {row[0]: row[1] for row in rows}
    if len(prices) != len(ids):
        raise StateConflictError("A product no longer exists.", "PRODUCT_NOT_FOUND")

    totals = compute_totals(request.items, prices, request.delivery_type)
    return Result(
        "CALCULATED",
        {
            "pricedItems": [i.model_dump(mode="json", by_alias=True) for i in totals.priced_items],
            "subtotal": format_money(totals.subtotal),
            "discountAmount": format_money(totals.discount_amount),
            "deliveryFee": format_money(totals.delivery_fee),
            "totalAmount": format_money(totals.total_amount),
        },
    )
