"""Upload order files, wait for their workflow runs and show the results. See run-orders.sh."""

import argparse
import json
import os
import time
import urllib.request
from datetime import UTC, datetime, timedelta
from pathlib import Path

from azure.identity import AzureCliCredential
from azure.storage.blob import ContainerClient
from db_admin import connect

ORDERS = Path(__file__).resolve().parent.parent / "tests" / "orders"
WORKFLOW = (
    f"https://management.azure.com/subscriptions/{os.environ['SUBSCRIPTION_ID']}"
    f"/resourceGroups/{os.environ['RESOURCE_GROUP']}/providers/Microsoft.Logic"
    "/workflows/logic-order-processing"
)
CREDENTIAL = AzureCliCredential()
RUN_TIMEOUT = 900


def get(url: str) -> dict:
    token = CREDENTIAL.get_token("https://management.azure.com/.default").token
    request = urllib.request.Request(url, headers={"Authorization": f"Bearer {token}"})
    with urllib.request.urlopen(request, timeout=60) as response:
        return json.load(response)


def get_all(path: str) -> list[dict]:
    items, url = [], f"{WORKFLOW}/{path}?api-version=2019-05-01"
    while url:
        page = get(url)
        items += page["value"]
        url = page.get("nextLink")
    return items


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value.rstrip("Z")[:26]).replace(tzinfo=UTC)


def recent_runs(since: datetime) -> list[dict]:
    page = get(f"{WORKFLOW}/runs?api-version=2019-05-01&$top=30")
    return [r for r in page["value"] if parse_time(r["properties"]["startTime"]) >= since]


def subject_of(run: dict) -> str:
    link = run["properties"]["trigger"].get("outputsLink", {}).get("uri")
    if not link:
        return ""
    with urllib.request.urlopen(link, timeout=60) as response:
        return json.load(response).get("body", {}).get("subject", "")


def wait_for_run(blob: str, uploaded: datetime) -> dict:
    """Find the run that this upload started and wait until it has ended."""
    deadline = time.monotonic() + RUN_TIMEOUT
    run_id = None
    while time.monotonic() < deadline:
        if run_id is None:
            for run in recent_runs(uploaded - timedelta(seconds=5)):
                if subject_of(run).endswith(f"/blobs/{blob}"):
                    run_id = run["name"]
        if run_id:
            run = get(f"{WORKFLOW}/runs/{run_id}?api-version=2019-05-01")
            if run["properties"]["status"] not in ("Running", "Waiting"):
                return run
        time.sleep(3)
    raise SystemExit(f"No finished run for {blob} after {RUN_TIMEOUT} s")


def executed_actions(run_id: str) -> tuple[dict[str, dict], int]:
    """Return the actions by name and the number of executions, with loops and retries."""
    actions = {a["name"]: a["properties"] for a in get_all(f"runs/{run_id}/actions")}
    count = 0
    for name, action in actions.items():
        if action["status"] == "Skipped":
            continue
        executions = [action]
        if name == "Check_product":
            repetitions = get_all(f"runs/{run_id}/actions/{name}/repetitions")
            executions = [r["properties"] for r in repetitions]
        # retryHistory holds the failed attempts; the final attempt is the action itself.
        count += sum(1 + len(e.get("retryHistory", [])) for e in executions)
    return actions, count


def read_stock(cursor) -> dict[str, int]:
    rows = cursor.execute("SELECT product_id, available_qty FROM dbo.products").fetchall()
    return {row[0]: row[1] for row in rows}


def read_order(cursor, order_id: str) -> str:
    row = cursor.execute(
        """
        SELECT o.status, o.reject_reason, o.total_amount, o.notification_status,
            p.status, p.attempt_count,
            (SELECT COUNT(*) FROM dbo.order_items AS i WHERE i.order_id = o.order_id)
        FROM dbo.orders AS o LEFT JOIN dbo.payments AS p ON p.order_id = o.order_id
        WHERE o.order_id = ?
        """,
        (order_id,),
    ).fetchone()
    if row is None:
        return "not stored"
    names = ("status", "reason", "total", "notification", "payment", "attempts", "items")
    return ", ".join(f"{n}={v}" for n, v in zip(names, row, strict=True))


def show(path: Path, uploaded: datetime, run: dict) -> None:
    properties = run["properties"]
    started, ended = parse_time(properties["startTime"]), parse_time(properties["endTime"])
    actions, count = executed_actions(run["name"])
    error = properties.get("error")
    print(f"\n### {path.name}\n\nRun: {run['name']}")
    print(f"Run status: {properties['status']}" + (f" {error}" if error else ""))
    print(
        f"Upload to run start: {(started - uploaded).total_seconds():.1f} s, "
        f"run duration: {(ended - started).total_seconds():.1f} s, action executions: {count}"
    )
    for name, action in sorted(actions.items(), key=lambda a: a[1].get("startTime", "")):
        history = action.get("retryHistory", [])
        if action["status"] != "Succeeded" and action["status"] != "Skipped" or history:
            print(f"- {name}: {action['status']} {action.get('code', '')}")
        for attempt in history:
            print(f"  - attempt at {attempt['startTime'][11:19]}: {attempt.get('code')}")
    skipped = sorted(n for n, a in actions.items() if a["status"] == "Skipped")
    print(f"Skipped: {', '.join(skipped) or 'none'}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("orders", nargs="+")
    for option in ("--together", "--skip-before", "--delete-blobs"):
        parser.add_argument(option, action="store_true")
    options = parser.parse_args()

    paths = []
    for name in options.orders:
        found = [Path(name)] if name.endswith(".json") else sorted(ORDERS.glob(f"{name}*.json"))
        if not found:
            raise SystemExit(f"No order file for {name}")
        paths += found

    url = f"https://{os.environ['DATA_STORAGE']}.blob.core.windows.net"
    container = ContainerClient(url, "orders", credential=CREDENTIAL)
    for group in [paths] if options.together else [[path] for path in paths]:
        before = None
        if not options.skip_before:
            with connect() as connection:
                before = read_stock(connection.cursor())
        uploads = []
        for path in group:
            blob = f"incoming/{path.stem}-{datetime.now(UTC):%H%M%S}.json"
            uploaded = datetime.now(UTC)
            container.upload_blob(blob, path.read_bytes())
            uploads.append((path, blob, uploaded))
        for path, blob, uploaded in uploads:
            show(path, uploaded, wait_for_run(blob, uploaded))
            if options.delete_blobs:
                container.delete_blob(blob)
        with connect() as connection:
            cursor = connection.cursor()
            for path in group:
                order_id = json.loads(path.read_text(encoding="utf-8"))["orderId"]
                print(f"Database {order_id}: {read_order(cursor, order_id)}")
            after = read_stock(cursor)
        if before is not None:
            changed = {p: f"{before[p]} -> {after[p]}" for p in after if before[p] != after[p]}
            print(f"Stock change: {changed or 'none'}")


if __name__ == "__main__":
    main()
