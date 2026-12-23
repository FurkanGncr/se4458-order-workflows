"""check-customer: the customer exists and is active. Read-only."""

from shared import db
from shared.models import CheckCustomerRequest, Result


def handle(request: CheckCustomerRequest) -> Result:
    with db.transaction() as cursor:
        row = cursor.execute(
            "SELECT status FROM dbo.customers WHERE customer_id = ?", (request.customer_id,)
        ).fetchone()
    if row is None:
        reason = "CUSTOMER_NOT_FOUND"
    elif row[0] != "ACTIVE":
        reason = "CUSTOMER_BLOCKED"
    else:
        reason = None
    return Result(reason or "ELIGIBLE", {"eligible": reason is None, "reason": reason})
