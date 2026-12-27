"""process-payment: simulated charge, at most one success per order.

No real payment provider is called. The payment token stored with the order selects the
outcome (README, Business Assumptions, item 19).
"""

import uuid
from typing import Literal

from shared import db
from shared.errors import PaymentDeclinedError, TransientError
from shared.models import ProcessPaymentRequest, Result

TRANSIENT_FAILURES = 2

ChargeOutcome = Literal["SUCCEEDED", "DECLINED", "TRANSIENT_FAILURE"]


def simulate_charge(token: str | None, attempt: int) -> ChargeOutcome:
    """TEST ONLY: pure simulation of a payment provider."""
    if token == "tok_declined":
        return "DECLINED"
    if token == "tok_transient_failure" and attempt <= TRANSIENT_FAILURES:
        return "TRANSIENT_FAILURE"
    return "SUCCEEDED"


def _charge(order_id: str) -> tuple[str, str | None]:
    """Run one attempt in one transaction. Return the outcome and the transaction reference.

    Failures are returned, not raised: an exception would roll back attempt_count, and an
    order with tok_transient_failure would then fail forever.
    """
    with db.transaction() as cursor:
        # UPDLOCK makes a second call for the same order wait until this one has committed.
        row = cursor.execute(
            """
            SELECT o.status, o.payment_token, o.total_amount, p.status, p.transaction_ref
            FROM dbo.orders AS o WITH (UPDLOCK, ROWLOCK)
            LEFT JOIN dbo.payments AS p ON p.order_id = o.order_id
            WHERE o.order_id = ?
            """,
            (order_id,),
        ).fetchone()
        if row is None:
            db.get_order_status(cursor, order_id)  # Raises ORDER_NOT_FOUND.
        order_status, token, amount, payment_status, reference = row

        if payment_status == "SUCCEEDED":
            return "ALREADY_SUCCEEDED", reference
        if payment_status == "DECLINED":
            return "DECLINED", None
        if order_status != "RESERVED":
            raise db.state_conflict(order_status)

        updated = cursor.execute(
            """
            UPDATE dbo.payments
            SET attempt_count = attempt_count + 1, updated_at = SYSUTCDATETIME()
            OUTPUT inserted.attempt_count
            WHERE order_id = ? AND status = N'PENDING'
            """,
            (order_id,),
        ).fetchone()
        if updated is None:
            attempt = 1
            cursor.execute(
                """
                INSERT INTO dbo.payments (order_id, status, amount, attempt_count)
                VALUES (?, N'PENDING', ?, 1)
                """,
                (order_id, amount),
            )
        else:
            attempt = updated[0]

        outcome = simulate_charge(token, attempt)
        if outcome == "TRANSIENT_FAILURE":
            cursor.execute(
                """
                UPDATE dbo.payments SET last_error = ?
                WHERE order_id = ? AND status = N'PENDING'
                """,
                (f"Simulated temporary failure on attempt {attempt}", order_id),
            )
            return outcome, None

        reference = f"SIM-{uuid.uuid4().hex}" if outcome == "SUCCEEDED" else None
        last_error = None if outcome == "SUCCEEDED" else "Card declined"
        cursor.execute(
            """
            UPDATE dbo.payments
            SET status = ?, transaction_ref = ?, last_error = ?, updated_at = SYSUTCDATETIME()
            WHERE order_id = ? AND status = N'PENDING'
            """,
            (outcome, reference, last_error, order_id),
        )
        if cursor.rowcount != 1:
            raise RuntimeError("The pending payment row was not updated.")
        if outcome == "SUCCEEDED":
            cursor.execute(
                """
                UPDATE dbo.orders SET status = N'PAID'
                WHERE order_id = ? AND status = N'RESERVED'
                """,
                (order_id,),
            )
            if cursor.rowcount != 1:
                raise RuntimeError("The reserved order was not updated.")
        return outcome, reference


def handle(request: ProcessPaymentRequest) -> Result:
    outcome, reference = _charge(request.order_id)
    # The attempt is committed at this point, so raising cannot undo it.
    if outcome == "TRANSIENT_FAILURE":
        raise TransientError("The payment provider is temporarily unavailable.")
    if outcome == "DECLINED":
        raise PaymentDeclinedError("The payment was declined.")
    return Result(outcome, {"paymentStatus": "SUCCEEDED", "transactionRef": reference})
