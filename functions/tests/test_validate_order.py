import json

import pytest

from order_functions.validate_order import blob_name_from_subject, validate_content
from shared.errors import ContractError

PREFIX = "/blobServices/default/containers/orders/blobs/"


def make_order(**changes):
    order = {
        "orderId": "ORD-1001",
        "customerId": "CUST-101",
        "items": [{"productId": "P100", "quantity": 2}, {"productId": "P200", "quantity": 1}],
        "paymentMethod": "CREDIT_CARD",
        "deliveryType": "EXPRESS",
    }
    order.update(changes)
    return order


def validate(order):
    return validate_content(json.dumps(order).encode())


def with_quantity(literal: str) -> bytes:
    """Insert the quantity as raw JSON text, so that 2 and 2.0 stay different."""
    return (
        json.dumps(make_order(items=[{"productId": "P100", "quantity": "Q"}]))
        .replace('"Q"', literal)
        .encode()
    )


def test_valid_order():
    result = validate(make_order())
    assert result["isValid"] and result["orderIdReadable"] and result["errors"] == []
    assert result["order"] == make_order(paymentToken=None)


@pytest.mark.parametrize("quantity", ["1", "100"])
def test_quantity_limits_are_valid(quantity):
    assert validate_content(with_quantity(quantity))["isValid"]


@pytest.mark.parametrize("quantity", ["0", "-1", "101", '"2"', "2.0", "2.5", "1e1", "true", "null"])
def test_invalid_quantity(quantity):
    result = validate_content(with_quantity(quantity))
    assert not result["isValid"] and result["orderIdReadable"]
    assert any(e.startswith("items.0.quantity:") for e in result["errors"])


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("customerId", "101"),
        ("customerId", "CUST-"),
        ("customerId", "CUST-١٠١"),  # Digits, but not ASCII digits.
        ("customerId", 101),
        ("customerId", None),
        ("items", []),
        ("items", None),
        ("items", [{"productId": f"P{n}", "quantity": 1} for n in range(51)]),
        ("items", [{"productId": "", "quantity": 1}]),
        ("items", [{"productId": "P100 ", "quantity": 1}]),
        ("items", [{"productId": 100, "quantity": 1}]),
        ("items", [{"quantity": 1}]),
        ("items", [{"productId": "P100", "quantity": 1}, {"productId": "P100", "quantity": 2}]),
        ("paymentMethod", "CASH"),
        ("paymentMethod", "credit_card"),
        ("deliveryType", "OVERNIGHT"),
        ("paymentToken", "tok_unknown"),
        ("paymentToken", ""),
    ],
)
def test_invalid_field(field, value):
    result = validate(make_order(**{field: value}))
    assert not result["isValid"] and result["orderIdReadable"]
    assert result["errors"] and all(e.startswith(field) for e in result["errors"])


@pytest.mark.parametrize("field", ["customerId", "items", "paymentMethod", "deliveryType"])
def test_missing_field(field):
    order = make_order()
    del order[field]
    assert not validate(order)["isValid"]


def test_fifty_items_are_valid():
    items = [{"productId": f"P{n}", "quantity": 1} for n in range(50)]
    assert validate(make_order(items=items))["isValid"]


@pytest.mark.parametrize("token", ["tok_success", "tok_transient_failure", "tok_declined", None])
def test_known_payment_tokens(token):
    assert validate(make_order(paymentToken=token))["isValid"]


def test_unknown_extra_fields_are_ignored():
    order = make_order(note="gift", items=[{"productId": "P100", "quantity": 1, "color": "red"}])
    result = validate(order)
    assert result["isValid"] and "note" not in result["order"]


def test_invalid_order_keeps_its_valid_fields():
    order = validate(make_order(customerId="bad", paymentToken="tok_declined"))["order"]
    assert order == {
        "orderId": "ORD-1001",
        "customerId": None,
        "paymentMethod": "CREDIT_CARD",
        "paymentToken": "tok_declined",
        "deliveryType": "EXPRESS",
        "items": [],
    }


def test_errors_do_not_repeat_the_rejected_value():
    result = validate(make_order(paymentToken="tok_secret_value"))
    assert "tok_secret_value" not in json.dumps(result)


@pytest.mark.parametrize(
    "content",
    [
        b"",
        b"not json",
        b"\xff\xfe\x00",
        b"[]",
        b"null",
        b'{"orderId": "ORD-1", "x": NaN}',
        b"[" * 200_000,
        *(
            json.dumps(make_order(orderId=value)).encode()
            for value in ["ABC", "ORD-", "ord-1", "ORD-1x", "ORD-1\n", " ORD-1", "", 1001, None]
        ),
        b'{"customerId": "CUST-101"}',
    ],
)
def test_unreadable_order_id(content):
    result = validate_content(content)
    assert not result["orderIdReadable"] and not result["isValid"]
    assert result["order"] is None and result["errors"]


def test_utf8_byte_order_mark_is_accepted():
    assert validate_content(b"\xef\xbb\xbf" + json.dumps(make_order()).encode())["isValid"]


def test_blob_name_from_subject():
    assert blob_name_from_subject(PREFIX + "incoming/a/T01.json") == "incoming/a/T01.json"


@pytest.mark.parametrize(
    "subject",
    [
        PREFIX + "other/T01.json",
        PREFIX + "incoming/../secret/T01.json",
        PREFIX + "incoming/T01.txt",
        "/blobServices/default/containers/reports/blobs/incoming/T01.json",
        "incoming/T01.json",
    ],
)
def test_blob_outside_the_incoming_folder_is_refused(subject):
    with pytest.raises(ContractError):
        blob_name_from_subject(subject)
