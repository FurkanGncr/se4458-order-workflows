"""release-inventory: compensation. Return reserved stock exactly once."""

from shared import db
from shared.models import ReleaseInventoryRequest, Result


def handle(request: ReleaseInventoryRequest) -> Result:
    with db.transaction() as cursor:
        cursor.execute(
            """
            UPDATE dbo.orders SET status = N'RELEASED'
            WHERE order_id = ? AND status = N'RESERVED'
            """,
            (request.order_id,),
        )
        if cursor.rowcount == 0:
            return _not_reserved(cursor, request.order_id)

        items = cursor.execute(
            """
            SELECT product_id, quantity FROM dbo.order_items
            WHERE order_id = ? ORDER BY product_id
            """,
            (request.order_id,),
        ).fetchall()
        for product_id, quantity in items:
            cursor.execute(
                """
                UPDATE dbo.products
                SET available_qty = available_qty + ?, updated_at = SYSUTCDATETIME()
                WHERE product_id = ?
                """,
                (quantity, product_id),
            )
    return Result("RELEASED", {"released": True, "paymentSucceeded": False})


def _not_reserved(cursor, order_id: str) -> Result:
    status = db.get_order_status(cursor, order_id)
    if status in ("PAID", "CONFIRMED"):
        # The payment succeeded but its response was lost: the stock belongs to the order.
        return Result("PAYMENT_SUCCEEDED", {"released": False, "paymentSucceeded": True})
    if status == "REJECTED":
        # Amounts are stored only by a reservation, so they show that stock was once reserved.
        row = cursor.execute(
            "SELECT total_amount FROM dbo.orders WHERE order_id = ?", (order_id,)
        ).fetchone()
        was_released = row[0] is not None
    else:
        was_released = status == "RELEASED"
    if not was_released:
        raise db.state_conflict(status)
    return Result("ALREADY_RELEASED", {"released": True, "paymentSucceeded": False})
