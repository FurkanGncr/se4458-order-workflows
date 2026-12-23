"""Smoke test of the deployed functions. Run it through smoke-test.sh.

The function key is read from Azure into memory. It is never printed or written to a file.
"""

import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

from azure.identity import AzureCliCredential
from azure.storage.blob import ContainerClient
from db_admin import connect, run_file

APP = os.environ["FUNCTION_APP"]
RUN_ID = f"smoke-{uuid.uuid4()}"
SUBJECT = "/blobServices/default/containers/orders/blobs/"
results: list[bool] = []


def read_key() -> str:
    command = ["az", "functionapp", "keys", "list", "--name", APP]
    command += ["--resource-group", os.environ["RESOURCE_GROUP"]]
    command += ["--query", "functionKeys.default", "-o", "tsv"]
    return subprocess.run(command, check=True, capture_output=True, text=True).stdout.strip()


KEY = read_key()


def post(function: str, body: dict) -> tuple[int, dict]:
    request = urllib.request.Request(
        f"https://{APP}.azurewebsites.net/api/{function}",
        data=json.dumps({"workflowRunId": RUN_ID, **body}).encode(),
        headers={"Content-Type": "application/json", "x-functions-key": KEY},
    )
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            status, raw = response.status, response.read()
    except urllib.error.HTTPError as error:
        status, raw = error.code, error.read()
    try:
        return status, json.loads(raw)
    except ValueError:
        return status, {"notJson": raw[:200].decode(errors="replace")}


def call(function: str, expected_status: int, expected: dict | None = None, **body) -> dict:
    """Call a function, print one table row and return the response body."""
    status, answer = post(function, body)
    expected = expected or {}
    actual = {key: answer.get(key) for key in expected} if status < 400 else answer
    passed = status == expected_status and (status >= 400 or actual == expected)
    record(function, f"{expected_status} {expected or ''}", f"{status} {actual or ''}", passed)
    return answer


def record(step: str, expected: str, actual: str, passed: bool) -> None:
    results.append(passed)
    print(f"| {step} | {expected.strip()} | {actual.strip()} | {'PASS' if passed else 'FAIL'} |")


def query(cursor, sql: str, *params) -> tuple:
    return tuple(cursor.execute(sql, params).fetchone())


def order_file(order_id: str, token: str | None, delivery: str) -> dict:
    return {
        "orderId": order_id,
        "customerId": "CUST-101",
        "items": [{"productId": "P100", "quantity": 2}, {"productId": "P200", "quantity": 1}],
        "paymentMethod": "CREDIT_CARD",
        "deliveryType": delivery,
        **({"paymentToken": token} if token else {}),
    }


def reserve_order(container: ContainerClient, order: dict, total: str) -> None:
    """Upload the file and call every step up to the reservation."""
    order_id = order["orderId"]
    blob = f"incoming/smoke-{order_id}.json"
    container.upload_blob(blob, json.dumps(order), overwrite=True)
    try:
        valid = call(
            "validate-order",
            200,
            {"orderIdReadable": True, "isValid": True, "errors": []},
            subject=SUBJECT + blob,
        )
    finally:
        container.delete_blob(blob)
    parsed = valid["order"]
    fields = ("orderId", "customerId", "paymentMethod", "paymentToken", "deliveryType")
    registration = {name: parsed[name] for name in fields} | {"sourceBlob": valid["sourceBlob"]}
    call("register-order", 200, {"isDuplicate": False}, **registration)
    call(
        "register-order",
        200,
        {"isDuplicate": True},
        **registration | {"workflowRunId": f"{RUN_ID}-other"},
    )
    call(
        "check-customer",
        200,
        {"eligible": True, "reason": None},
        orderId=order_id,
        customerId=parsed["customerId"],
    )
    for item in parsed["items"]:
        call("check-product", 200, {"available": True, "reason": None}, orderId=order_id, **item)
    totals = call(
        "calculate-total",
        200,
        {"totalAmount": total},
        orderId=order_id,
        items=parsed["items"],
        deliveryType=parsed["deliveryType"],
    )
    call("reserve-inventory", 200, {"reserved": True}, orderId=order_id, **totals)


def measure_parallel_checks(label: str) -> None:
    """Time the parallel step of T5: one check-customer and three check-product calls."""
    order = {"orderId": "ORD-9000"}
    calls = [("check-customer", {**order, "customerId": "CUST-102"})]
    for product_id, quantity in (("P100", 2), ("P200", 1), ("P300", 2)):
        calls.append(("check-product", {**order, "productId": product_id, "quantity": quantity}))

    def timed(arguments):
        started = time.perf_counter()
        status, _ = post(*arguments)
        return status, time.perf_counter() - started

    started = time.perf_counter()
    with ThreadPoolExecutor(len(calls)) as pool:
        answers = list(pool.map(timed, calls))
    total = time.perf_counter() - started
    for (function, body), (status, seconds) in zip(calls, answers, strict=True):
        results.append(status == 200)
        print(f"| {label} | {function} {body.get('productId', '')} | {status} | {seconds:.2f} s |")
    print(f"| {label} | all four | | {total:.2f} s |")


def full_test() -> None:
    credential = AzureCliCredential()
    url = f"https://{os.environ['DATA_STORAGE']}.blob.core.windows.net"
    container = ContainerClient(url, "orders", credential=credential)
    stock = "SELECT SUM(available_qty) FROM dbo.products WHERE product_id IN (N'P100', N'P200')"
    state = """
        SELECT o.status, o.reject_reason, o.notification_status, p.status, p.attempt_count
        FROM dbo.orders AS o JOIN dbo.payments AS p ON p.order_id = o.order_id
        WHERE o.order_id = ?
    """
    with connect() as connection:
        cursor = connection.cursor()
        if query(cursor, "SELECT COUNT(*) FROM dbo.orders")[0]:
            raise SystemExit("The orders table is not empty. The smoke test would delete its data.")
        try:
            before = query(cursor, stock)[0]

            print("\nConfirmed order\n\n| Step | Expected | Actual | Result |\n|---|---|---|---|")
            paid = {"orderId": "ORD-9001"}
            reserve_order(container, order_file("ORD-9001", None, "EXPRESS"), "145.00")
            call("process-payment", 200, {"paymentStatus": "SUCCEEDED"}, **paid)
            call("process-payment", 200, {"paymentStatus": "SUCCEEDED"}, **paid)
            call("finalize-order", 200, {"status": "CONFIRMED"}, rejectReason="", **paid)
            call("send-notification", 200, {"notificationStatus": "SENT"}, **paid)
            expected = ("CONFIRMED", None, "SENT", "SUCCEEDED", 1)
            actual = query(cursor, state, "ORD-9001")
            record("database: order", str(expected), str(actual), actual == expected)
            left = query(cursor, stock)[0]
            record("database: stock sold", "3", str(before - left), before - left == 3)

            print("\nDeclined payment\n\n| Step | Expected | Actual | Result |\n|---|---|---|---|")
            declined = {"orderId": "ORD-9002"}
            reserve_order(container, order_file("ORD-9002", "tok_declined", "STANDARD"), "130.00")
            call("process-payment", 402, **declined)
            call(
                "release-inventory", 200, {"released": True, "paymentSucceeded": False}, **declined
            )
            call(
                "finalize-order",
                200,
                {"status": "REJECTED"},
                rejectReason="PAYMENT_DECLINED",
                **declined,
            )
            call("send-notification", 200, {"notificationStatus": "SENT"}, **declined)
            expected = ("REJECTED", "PAYMENT_DECLINED", "SENT", "DECLINED", 1)
            actual = query(cursor, state, "ORD-9002")
            record("database: order", str(expected), str(actual), actual == expected)
            now_left = query(cursor, stock)[0]
            record("database: stock returned", str(left), str(now_left), now_left == left)

            print("\nReport\n\n| Step | Expected | Actual | Result |\n|---|---|---|---|")
            # A reference time in the next window makes the current window the reported one.
            reference = datetime.now(UTC) + timedelta(minutes=5)
            end = reference.replace(minute=reference.minute // 5 * 5, second=0, microsecond=0)
            start = end - timedelta(minutes=5)
            total, revenue = query(
                cursor,
                """
                SELECT COUNT(*), COALESCE(SUM(CASE WHEN status = N'CONFIRMED'
                    THEN total_amount ELSE 0 END), 0)
                FROM dbo.orders WHERE processed_at >= ? AND processed_at < ?
                """,
                start.replace(tzinfo=None),
                end.replace(tzinfo=None),
            )
            call(
                "generate-report",
                200,
                {"totalProcessedOrders": total, "totalRevenue": f"{revenue:.2f}"},
                period="FIVE_MINUTES",
                referenceTime=reference.isoformat(),
            )
        finally:
            run_file(cursor, "reset_demo.sql")


if __name__ == "__main__":
    print(f"workflowRunId: {RUN_ID}")
    if "--parallel" in sys.argv:
        print("| Run | Call | Status | Duration |\n|---|---|---|---|")
        measure_parallel_checks("first")
        measure_parallel_checks("second")
    elif "--connection" in sys.argv:
        call(
            "check-customer",
            200,
            {"eligible": True, "reason": None},
            orderId="ORD-9000",
            customerId="CUST-101",
        )
    else:
        full_test()
    print(f"\n{sum(results)} of {len(results)} checks passed")
    sys.exit(0 if all(results) else 1)
