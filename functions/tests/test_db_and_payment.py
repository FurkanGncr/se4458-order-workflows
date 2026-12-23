"""Transaction behaviour, checked with a fake connection. Real SQL runs in test_integration.py."""

from decimal import Decimal

import mssql_python
import pytest

from order_functions import process_payment
from shared import db
from shared.errors import PaymentDeclinedError, TransientError
from shared.models import ProcessPaymentRequest

REQUEST = ProcessPaymentRequest(order_id="ORD-1", workflow_run_id="run-1")


class FakeConnection:
    """Returns the scripted rows in order and records what happens."""

    def __init__(self, rows=()):
        self.rows = list(rows)
        self.events = []
        self.rowcount = 1

    def cursor(self):
        return self

    def execute(self, sql, params=()):
        self.events.append(" ".join(sql.split()))
        return self

    def fetchone(self):
        return self.rows.pop(0)

    def commit(self):
        self.events.append("COMMIT")

    def rollback(self):
        self.events.append("ROLLBACK")

    def close(self):
        self.events.append("CLOSE")


@pytest.fixture
def connect(monkeypatch):
    def _connect(rows=()):
        connection = FakeConnection(rows)
        monkeypatch.setattr(db, "_connect", lambda: connection)
        return connection

    return _connect


def sql_error(cls, sqlstate=None, native_error=None):
    return cls("driver", "detail", sqlstate=sqlstate, native_error=native_error)


@pytest.mark.parametrize(
    ("sqlstate", "native_error"),
    [("42000", 40613), ("40001", 1205), ("08S01", None), ("08001", None), ("HYT00", None)],
)
def test_transient_sql_errors_become_503(connect, sqlstate, native_error):
    connection = connect()
    with pytest.raises(TransientError), db.transaction():
        raise sql_error(mssql_python.OperationalError, sqlstate, native_error)
    assert connection.events == ["ROLLBACK", "CLOSE"]


def test_other_sql_errors_are_not_hidden(connect):
    connection = connect()
    with pytest.raises(mssql_python.ProgrammingError), db.transaction():
        raise sql_error(mssql_python.ProgrammingError, "42S02", 208)
    assert connection.events == ["ROLLBACK", "CLOSE"]


def test_connection_failure_becomes_503(monkeypatch):
    def fail():
        raise sql_error(mssql_python.OperationalError, "42000", 40613)

    monkeypatch.setattr(db, "_connect", fail)
    with pytest.raises(TransientError), db.transaction():
        pass


@pytest.mark.parametrize(
    ("token", "attempt", "outcome"),
    [
        (None, 1, "SUCCEEDED"),
        ("tok_success", 1, "SUCCEEDED"),
        ("tok_declined", 1, "DECLINED"),
        ("tok_transient_failure", 1, "TRANSIENT_FAILURE"),
        ("tok_transient_failure", 2, "TRANSIENT_FAILURE"),
        ("tok_transient_failure", 3, "SUCCEEDED"),
    ],
)
def test_simulate_charge(token, attempt, outcome):
    assert process_payment.simulate_charge(token, attempt) == outcome


def order_row(token=None, order_status="RESERVED", payment_status=None, reference=None):
    return (order_status, token, Decimal("80.00"), payment_status, reference)


def test_temporary_failure_is_committed_before_the_503(connect):
    connection = connect([order_row("tok_transient_failure", payment_status="PENDING"), (2,)])
    with pytest.raises(TransientError):
        process_payment.handle(REQUEST)
    assert connection.events[-2:] == ["COMMIT", "CLOSE"]
    assert any("attempt_count = attempt_count + 1" in e for e in connection.events)


def test_decline_is_committed_before_the_402(connect):
    connection = connect([order_row("tok_declined"), None])
    with pytest.raises(PaymentDeclinedError):
        process_payment.handle(REQUEST)
    assert connection.events[-2:] == ["COMMIT", "CLOSE"]


@pytest.mark.parametrize("order_status", ["RESERVED", "RELEASED", "REJECTED"])
def test_declined_payment_stays_declined_without_a_new_attempt(connect, order_status):
    row = order_row("tok_declined", order_status, "DECLINED")
    connection = connect([row])
    with pytest.raises(PaymentDeclinedError):
        process_payment.handle(REQUEST)
    assert not any(e.startswith(("UPDATE", "INSERT")) for e in connection.events)


def test_successful_payment_is_not_charged_again(connect):
    connection = connect([order_row(None, "PAID", "SUCCEEDED", "SIM-1")])
    result = process_payment.handle(REQUEST)
    assert result.body == {"paymentStatus": "SUCCEEDED", "transactionRef": "SIM-1"}
    assert not any(e.startswith(("UPDATE", "INSERT")) for e in connection.events)
