"""send-notification: simulated customer notification. Never changes the order status."""

from shared import db
from shared.errors import TransientError
from shared.models import Result, SendNotificationRequest

FAILING_DOMAIN = "@fail.example"  # TEST ONLY (README, assumption 19)


def compose(order_id: str, status: str) -> tuple[str, str]:
    """Return the notification type and message."""
    if status == "CONFIRMED":
        return "ORDER_CONFIRMED", f"Your order {order_id} is confirmed."
    return "ORDER_REJECTED", f"Your order {order_id} could not be processed."


def _set_status(cursor, order_id: str, status: str) -> bool:
    cursor.execute(
        """
        UPDATE dbo.orders SET notification_status = ?
        WHERE order_id = ? AND notification_status IN (N'PENDING', N'FAILED')
        """,
        (status, order_id),
    )
    return cursor.rowcount == 1


def _send(order_id: str) -> str:
    """Return the outcome. A failure is returned, not raised, so that FAILED is committed."""
    with db.transaction() as cursor:
        row = cursor.execute(
            """
            SELECT o.status, o.notification_status, c.customer_id, c.email
            FROM dbo.orders AS o WITH (UPDLOCK, ROWLOCK)
            LEFT JOIN dbo.customers AS c ON c.customer_id = o.customer_id
            WHERE o.order_id = ?
            """,
            (order_id,),
        ).fetchone()
        if row is None:
            db.get_order_status(cursor, order_id)  # Raises ORDER_NOT_FOUND.
        status, notification_status, customer_id, email = row

        if status not in ("CONFIRMED", "REJECTED"):
            raise db.state_conflict(status)
        if notification_status in ("SENT", "SKIPPED"):
            return notification_status

        if customer_id is None:
            outcome = "SKIPPED"
        elif email.lower().endswith(FAILING_DOMAIN):
            outcome = "FAILED"
        else:
            outcome = "SENT"
        if _set_status(cursor, order_id, outcome) and outcome == "SENT":
            cursor.execute(
                """
                INSERT INTO dbo.notifications (order_id, customer_id, type, message)
                VALUES (?, ?, ?, ?)
                """,
                (order_id, customer_id, *compose(order_id, status)),
            )
        return outcome


def handle(request: SendNotificationRequest) -> Result:
    outcome = _send(request.order_id)
    if outcome == "FAILED":
        raise TransientError("The notification could not be sent.", "NOTIFICATION_FAILED")
    return Result(outcome, {"notificationStatus": outcome})
