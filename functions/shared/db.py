"""Database access: one short transaction per block, with transient errors translated."""

import contextlib
import os
from collections.abc import Iterator
from typing import Any

import mssql_python

from shared.errors import StateConflictError, TransientError

LOGIN_TIMEOUT_SECONDS = 30
QUERY_TIMEOUT_SECONDS = 30

# Timeouts, lost connections, deadlocks.
_TRANSIENT_SQLSTATES = {"HYT00", "HYT01", "08001", "08S01", "08007", "40001", "40003"}
# Azure SQL throttling, failover and resume from auto-pause (40613), deadlock, lock timeout.
_TRANSIENT_NATIVE_ERRORS = {
    1205, 1222, 10928, 10929, 40197, 40501, 40613, 49918, 49919, 49920,
}  # fmt: skip


def is_transient(error: BaseException) -> bool:
    return isinstance(error, mssql_python.Error) and (
        error.sqlstate in _TRANSIENT_SQLSTATES or error.native_error in _TRANSIENT_NATIVE_ERRORS
    )


def _connect() -> Any:
    connection = mssql_python.connect(
        os.environ["SQL_CONNECTION_STRING"], autocommit=False, timeout=LOGIN_TIMEOUT_SECONDS
    )
    connection.timeout = QUERY_TIMEOUT_SECONDS
    return connection


@contextlib.contextmanager
def transaction() -> Iterator[Any]:
    """Yield a cursor. Commit when the block ends normally, roll back on any exception.

    To keep a change and still report an error, let the block finish and raise afterwards.
    """
    connection = None
    try:
        connection = _connect()
        yield connection.cursor()
        connection.commit()
    except BaseException as error:
        if connection is not None:
            with contextlib.suppress(Exception):
                connection.rollback()
        if is_transient(error):
            raise TransientError("The database is temporarily unavailable.") from error
        raise
    finally:
        if connection is not None:
            with contextlib.suppress(Exception):
                connection.close()


def get_order_status(cursor: Any, order_id: str) -> str:
    """Return the current status. Used to explain why a conditional UPDATE matched no row."""
    row = cursor.execute("SELECT status FROM dbo.orders WHERE order_id = ?", (order_id,)).fetchone()
    if row is None:
        raise StateConflictError("The order does not exist.", "ORDER_NOT_FOUND")
    return row[0]


def state_conflict(status: str) -> StateConflictError:
    return StateConflictError(f"This step cannot run for an order in status {status}.")
