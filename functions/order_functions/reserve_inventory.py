"""reserve-inventory: decrement stock and store items and amounts, all or nothing."""

from shared import db
from shared.models import ReserveInventoryRequest, Result


class _InsufficientStock(Exception):
    """Raised inside the transaction so that every change in it is rolled back."""


def handle(request: ReserveInventoryRequest) -> Result:
    # The same product order everywhere prevents deadlocks between orders.
    items = sorted(request.priced_items, key=lambda item: item.product_id)
    try:
        with db.transaction() as cursor:
            # Also locks the order row, so a second call for this order waits here.
            cursor.execute(
                """
                UPDATE dbo.orders
                SET status = N'RESERVED', subtotal = ?, discount_amount = ?,
                    delivery_fee = ?, total_amount = ?
                WHERE order_id = ? AND status = N'RECEIVED'
                """,
                (
                    request.subtotal,
                    request.discount_amount,
                    request.delivery_fee,
                    request.total_amount,
                    request.order_id,
                ),
            )
            if cursor.rowcount == 0:
                status = db.get_order_status(cursor, request.order_id)
                if status in ("RESERVED", "PAID", "CONFIRMED"):
                    return Result("ALREADY_RESERVED", {"reserved": True, "reason": None})
                raise db.state_conflict(status)

            for item in items:
                cursor.execute(
                    """
                    UPDATE dbo.products
                    SET available_qty = available_qty - ?, updated_at = SYSUTCDATETIME()
                    WHERE product_id = ? AND available_qty >= ?
                    """,
                    (item.quantity, item.product_id, item.quantity),
                )
                if cursor.rowcount == 0:
                    raise _InsufficientStock
            for item in items:
                cursor.execute(
                    """
                    INSERT INTO dbo.order_items
                        (order_id, product_id, quantity, unit_price_at_purchase, line_total)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (
                        request.order_id,
                        item.product_id,
                        item.quantity,
                        item.unit_price,
                        item.line_total,
                    ),
                )
    except _InsufficientStock:
        reason = "INSUFFICIENT_STOCK"
        return Result(reason, {"reserved": False, "reason": reason})
    return Result("RESERVED", {"reserved": True, "reason": None})
