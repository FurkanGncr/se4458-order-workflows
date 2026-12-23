import json
import logging

import azure.functions as func
import pytest

from shared import models
from shared.errors import PaymentDeclinedError, StateConflictError, TransientError
from shared.http import run
from shared.models import Result

ORDER = {"orderId": "ORD-1", "workflowRunId": "run-1"}


def call(body, handle, model=models.ProcessPaymentRequest):
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    response = run("test", model, handle, func.HttpRequest("POST", "/", body=raw))
    return response.status_code, json.loads(response.get_body())


def raising(error):
    def handle(_):
        raise error

    return handle


def test_success_and_log_fields(caplog):
    caplog.set_level(logging.INFO)
    assert call(ORDER, lambda r: Result("DONE", {"a": 1})) == (200, {"a": 1})
    record = json.loads(caplog.records[-1].message)
    assert record["orderId"] == "ORD-1" and record["workflowRunId"] == "run-1"
    assert record["function"] == "test" and record["outcome"] == "DONE"


@pytest.mark.parametrize(
    ("error", "status"),
    [
        (PaymentDeclinedError("x"), 402),
        (StateConflictError("x"), 409),
        (TransientError("x"), 503),
    ],
)
def test_error_status(error, status):
    assert call(ORDER, raising(error)) == (status, {"error": {"code": error.code, "message": "x"}})


def test_unexpected_error_is_logged_but_not_returned(caplog):
    status, body = call(ORDER, raising(RuntimeError("internal detail")))
    assert status == 500 and "internal detail" not in json.dumps(body)
    assert "internal detail" in caplog.text


@pytest.mark.parametrize(
    "body", [b"", b"not json", b"[]", {}, {**ORDER, "extra": 1}, {**ORDER, "orderId": "ABC"}]
)
def test_contract_errors_are_400(body):
    assert call(body, lambda r: Result("DONE"))[0] == 400


def test_rejected_token_is_not_returned_or_logged(caplog):
    caplog.set_level(logging.DEBUG)
    body = {
        **ORDER,
        "sourceBlob": "orders/incoming/a.json",
        "customerId": None,
        "paymentMethod": None,
        "paymentToken": "tok_secret_value",
        "deliveryType": None,
    }
    status, response = call(body, lambda r: Result("DONE"), models.RegisterOrderRequest)
    assert status == 400
    assert "tok_secret_value" not in json.dumps(response) + caplog.text


def reservation(**changes):
    body = {
        **ORDER,
        "pricedItems": [
            {"productId": "P100", "quantity": 2, "unitPrice": "25.00", "lineTotal": "50.00"}
        ],
        "subtotal": "50.00",
        "discountAmount": "0.00",
        "deliveryFee": "15.00",
        "totalAmount": "65.00",
    }
    return {**body, **changes}


def test_money_is_accepted_as_a_two_decimal_string():
    ok = call(reservation(), lambda r: Result("DONE"), models.ReserveInventoryRequest)
    assert ok[0] == 200


@pytest.mark.parametrize("total", [65.00, 65, "65", "65.0", "65.000", "-65.00", "64.00", "NaN"])
def test_wrong_money_is_400(total):
    body = reservation(totalAmount=total)
    assert call(body, lambda r: Result("DONE"), models.ReserveInventoryRequest)[0] == 400


def test_finalize_needs_an_explicit_reject_reason():
    model = models.FinalizeOrderRequest
    assert call(ORDER, lambda r: Result("DONE"), model)[0] == 400
    for reason in ("", None, "SYSTEM_ERROR"):
        assert call({**ORDER, "rejectReason": reason}, lambda r: Result("DONE"), model)[0] == 200


def test_report_reference_time():
    model = models.GenerateReportRequest
    body = {"workflowRunId": "run-1", "period": "DAILY"}
    good = {**body, "referenceTime": "2026-12-25T10:01:00.1234567Z"}  # Logic Apps format.
    naive = {**body, "referenceTime": "2026-12-25T10:01:00"}
    assert call(good, lambda r: Result("DONE"), model)[0] == 200
    assert call(naive, lambda r: Result("DONE"), model)[0] == 400
