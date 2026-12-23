"""register-order: insert the order as RECEIVED and detect duplicates."""

import mssql_python

from shared import db
from shared.models import RegisterOrderRequest, Result


def handle(request: RegisterOrderRequest) -> Result:
    try:
        with db.transaction() as cursor:
            cursor.execute(
                """
                INSERT INTO dbo.orders (order_id, customer_id, status, payment_method,
                    payment_token, delivery_type, source_blob, workflow_run_id)
                VALUES (?, ?, N'RECEIVED', ?, ?, ?, ?, ?)
                """,
                (
                    request.order_id,
                    request.customer_id,
                    request.payment_method,
                    request.payment_token,
                    request.delivery_type,
                    request.source_blob,
                    request.workflow_run_id,
                ),
            )
        return Result("REGISTERED", {"isDuplicate": False})
    except mssql_python.IntegrityError:
        # The primary key decides the race, so two simultaneous inserts cannot both succeed.
        with db.transaction() as cursor:
            row = cursor.execute(
                "SELECT workflow_run_id FROM dbo.orders WHERE order_id = ?", (request.order_id,)
            ).fetchone()
        if row is None:
            raise  # Another constraint failed: this is a defect, not a duplicate.

    if row[0] == request.workflow_run_id:
        return Result("ALREADY_REGISTERED_BY_THIS_RUN", {"isDuplicate": False})
    return Result("DUPLICATE", {"isDuplicate": True})
