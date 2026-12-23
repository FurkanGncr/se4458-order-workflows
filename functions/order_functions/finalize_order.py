"""finalize-order: set the final status, CONFIRMED or REJECTED."""

from shared import db
from shared.models import FinalizeOrderRequest, Result

_CONFIRM = """
    UPDATE dbo.orders
    SET status = N'CONFIRMED', processed_at = SYSUTCDATETIME()
    WHERE order_id = ? AND status = N'PAID'
"""
_REJECT = """
    UPDATE dbo.orders
    SET status = N'REJECTED', reject_reason = ?, processed_at = SYSUTCDATETIME()
    WHERE order_id = ? AND status IN (N'RECEIVED', N'RELEASED')
"""


def handle(request: FinalizeOrderRequest) -> Result:
    target = "REJECTED" if request.reject_reason else "CONFIRMED"
    with db.transaction() as cursor:
        if target == "REJECTED":
            cursor.execute(_REJECT, (request.reject_reason, request.order_id))
        else:
            cursor.execute(_CONFIRM, (request.order_id,))
        if cursor.rowcount == 1:
            return Result(target, {"status": target})

        # A PAID order can never become REJECTED: it ends here with a 409.
        status = db.get_order_status(cursor, request.order_id)
        if status != target:
            raise db.state_conflict(status)
        return Result(f"ALREADY_{target}", {"status": target})
