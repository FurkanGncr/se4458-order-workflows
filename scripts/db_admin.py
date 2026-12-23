"""Database administration, run through with-sql-access.sh.

Commands: init [--use-sid] | reset
"""

import os
import re
import sys
import time
import uuid
from pathlib import Path

import mssql_python

DATABASE_DIR = Path(__file__).resolve().parent.parent / "database"

# Only what the functions use. No db_owner, no DELETE, no schema changes.
PERMISSIONS = [
    "SELECT ON dbo.customers",
    "SELECT ON dbo.products",
    "UPDATE ON dbo.products (available_qty, updated_at)",
    "SELECT, INSERT, UPDATE ON dbo.orders",
    "SELECT, INSERT ON dbo.order_items",
    "SELECT, INSERT, UPDATE ON dbo.payments",
    "INSERT ON dbo.notifications",
]


def connect():
    """Connect, waiting while a paused database resumes or a firewall rule takes effect."""
    for attempt in range(10):
        try:
            return mssql_python.connect(
                os.environ["SQL_CONNECTION_STRING"], autocommit=True, timeout=30
            )
        except mssql_python.Error as error:
            # 40613: resuming. 40615: firewall rule not active yet.
            if error.native_error not in (40613, 40615) or attempt == 9:
                raise
            time.sleep(6)


def run_file(cursor, name: str) -> None:
    cursor.execute((DATABASE_DIR / name).read_text(encoding="utf-8"))
    while cursor.nextset():  # Reads every result, so an error in a later statement is raised.
        pass
    print(f"Applied {name}")


def create_user(cursor, use_sid: bool) -> None:
    name = os.environ["IDENTITY_NAME"]
    if not re.fullmatch(r"[A-Za-z0-9-]+", name):
        raise ValueError("Unexpected identity name")
    exists = cursor.execute(
        "SELECT 1 FROM sys.database_principals WHERE name = ?", (name,)
    ).fetchone()
    if exists:
        print(f"User {name} already exists")
    elif use_sid:
        sid = uuid.UUID(os.environ["IDENTITY_CLIENT_ID"]).bytes_le.hex()
        cursor.execute(f"CREATE USER [{name}] WITH SID = 0x{sid}, TYPE = E")
        print(f"Created user {name} from its SID")
    else:
        cursor.execute(f"CREATE USER [{name}] FROM EXTERNAL PROVIDER")
        print(f"Created user {name} from Entra ID")
    for permission in PERMISSIONS:
        cursor.execute(f"GRANT {permission} TO [{name}]")
    print(f"Granted {len(PERMISSIONS)} table permissions")


def main() -> None:
    command, *options = sys.argv[1:] or [""]
    with connect() as connection:
        cursor = connection.cursor()
        if command == "init":
            run_file(cursor, "001_schema.sql")
            run_file(cursor, "002_seed.sql")
            create_user(cursor, use_sid="--use-sid" in options)
        elif command == "reset":
            run_file(cursor, "reset_demo.sql")
        else:
            raise SystemExit(__doc__)


if __name__ == "__main__":
    main()
