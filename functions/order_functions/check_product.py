"""check-product: one product exists and has enough stock. Read-only.

This is an early check. Only reserve-inventory guarantees the stock.
"""

from shared import db
from shared.models import CheckProductRequest, Result


def handle(request: CheckProductRequest) -> Result:
    with db.transaction() as cursor:
        row = cursor.execute(
            "SELECT available_qty FROM dbo.products WHERE product_id = ?", (request.product_id,)
        ).fetchone()
    if row is None:
        reason = "PRODUCT_NOT_FOUND"
    elif row[0] < request.quantity:
        reason = "INSUFFICIENT_STOCK"
    else:
        reason = None
    body = {"productId": request.product_id, "available": reason is None, "reason": reason}
    return Result(reason or "AVAILABLE", body)
