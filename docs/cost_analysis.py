"""Arithmetic of the README section "Cost Analysis". Needs no Azure access and no packages.

Run: python3 docs/cost_analysis.py
Prices: Azure Retail Prices API, region francecentral, pay-as-you-go, USD, read 26 December 2026.
"""

# --- Unit prices -------------------------------------------------------------
BUILT_IN_ACTION = 0.000045  # per execution, after the first 4,000 a month
STANDARD_CONNECTOR = 0.000145  # per call
FUNCTION_EXECUTIONS = 0.40 / 1e6  # Flex Consumption, on demand (0.000004 per 10)
FUNCTION_GB_SECOND = 0.000026
SQL_VCORE_HOUR = 0.652198  # General Purpose serverless, Gen5
SQL_STORAGE_GB = 0.14375  # per GB and month
BLOB_WRITE = 0.059 / 1e4  # Hot LRS
BLOB_READ = 0.0047 / 1e4
EVENT_GRID_OPERATION = 0.06 / 1e5
LOG_GB = 2.76  # Analytics Logs ingestion
STANDARD_VCPU_HOUR, STANDARD_GIB_HOUR = 0.2067, 0.0148  # Logic Apps Standard

# --- Monthly free allowances -------------------------------------------------
FREE_ACTIONS = 4_000
FREE_EXECUTIONS, FREE_GB_SECONDS = 250_000, 100_000
FREE_SQL_VCORE_SECONDS, FREE_SQL_GB = 100_000, 32
FREE_EVENT_OPERATIONS = 100_000
FREE_LOG_GB = 5

# --- Measured in this project ------------------------------------------------
CONNECTOR_CALLS_PER_ORDER = 2  # 30 billed calls for 15 files on 23 December
GB_SECONDS_PER_EXECUTION = 101.35 / 170  # billed on 23 December
RETENTION_PER_RUN = 7.011830806812e-05 / 15  # USD, billed on 23 December
SQL_AVERAGE_VCORES = 2371.144 / 3600  # app_cpu_billed, 23 December 21:00-22:00 UTC
LOG_KB_PER_ORDER = (938.307 + 126.618 + 564.224 + 368.403 + 27.447) / 12  # 26 December

HOURS_PER_MONTH = 730


def actions(items: int, retries: int = 0) -> int:
    """Billed built-in actions of a confirmed order."""
    return 21 + items + retries


def function_calls(items: int) -> int:
    return 8 + items


def scenario(name, *, orders, built_in, executions, reports, sql_vcore_hours, sql_gb):
    log_gb = orders * LOG_KB_PER_ORDER / 1e6
    gb_seconds = executions * GB_SECONDS_PER_EXECUTION
    connectors = orders * CONNECTOR_CALLS_PER_ORDER
    events = orders * 2  # one publish and one delivery

    def over(used, free):
        return max(0, used - free)

    rows = [
        ("Logic Apps: built-in actions", f"{built_in:,}",
         built_in * BUILT_IN_ACTION, over(built_in, FREE_ACTIONS) * BUILT_IN_ACTION),
        ("Logic Apps: trigger (standard connector)", f"{connectors:,} calls",
         connectors * STANDARD_CONNECTOR, connectors * STANDARD_CONNECTOR),
        ("Logic Apps: run history storage", f"{orders + reports:,} runs",
         (orders + reports) * RETENTION_PER_RUN, (orders + reports) * RETENTION_PER_RUN),
        ("Functions: executions", f"{executions:,}",
         executions * FUNCTION_EXECUTIONS, over(executions, FREE_EXECUTIONS) * FUNCTION_EXECUTIONS),
        ("Functions: compute", f"{gb_seconds:,.0f} GB-s",
         gb_seconds * FUNCTION_GB_SECOND, over(gb_seconds, FREE_GB_SECONDS) * FUNCTION_GB_SECOND),
        ("Azure SQL: compute", f"{sql_vcore_hours:,.2f} vCore-hours",
         sql_vcore_hours * SQL_VCORE_HOUR,
         over(sql_vcore_hours, FREE_SQL_VCORE_SECONDS / 3600) * SQL_VCORE_HOUR),
        ("Azure SQL: storage", f"{sql_gb} GB-months",
         sql_gb * SQL_STORAGE_GB, over(sql_gb, FREE_SQL_GB) * SQL_STORAGE_GB),
        ("Blob Storage: write and read", f"{orders + reports:,} + {orders:,}",
         *[(orders + reports) * BLOB_WRITE + orders * BLOB_READ] * 2),
        ("Event Grid: operations", f"{events:,}",
         events * EVENT_GRID_OPERATION, over(events, FREE_EVENT_OPERATIONS) * EVENT_GRID_OPERATION),
        ("Log Analytics: ingestion", f"{log_gb:,.3f} GB",
         log_gb * LOG_GB, over(log_gb, FREE_LOG_GB) * LOG_GB),
    ]
    before, after = sum(r[2] for r in rows), sum(r[3] for r in rows)
    digits = 5 if before < 10 else 2
    print(f"\n### {name}\n\n| Item | Quantity | Before free allowances | After |\n|---|---|---|---|")
    for item, quantity, gross, net in rows:
        print(f"| {item} | {quantity} | {gross:,.{digits}f} | {net:,.{digits}f} |")
    print(f"| **Total (USD)** | | **{before:,.{digits}f}** | **{after:,.{digits}f}** |")
    print(f"Per order: {before / orders:.5f} before, {after / orders:.5f} after")
    return before, after


# One run of T1-T13. Actions per order file, in the order T1 ... T8, T10, T12, T13a, T13b.
T_ACTIONS = [23, 13, 18, 18, 24, 24, 26, 5, 22, 25, 22, 21]
DEMO_REPORTS = 3
ACTIONS_PER_REPORT = 5  # 4 actions and the Recurrence trigger
demo_actions = sum(T_ACTIONS) + DEMO_REPORTS * ACTIONS_PER_REPORT

NORMAL_ORDERS = 3_000 * 30
CAMPAIGN_ORDERS = 100_000
ITEMS = 2

print("Billed actions, T1-T13:", sum(T_ACTIONS), "+", DEMO_REPORTS * ACTIONS_PER_REPORT, "=", demo_actions)
# 23 December: T1-T8, three more rejected orders, three failed runs, one with a paused database.
print("Check against the invoice of 23 December (312):",
      sum([23, 13, 18, 18, 24, 24, 26, 5]) + sum([19, 21, 21]) + 3 * 25 + 25)

scenario("Demo: one run of T1-T13", orders=12, built_in=demo_actions, executions=100,
         reports=DEMO_REPORTS, sql_vcore_hours=1 * SQL_AVERAGE_VCORES, sql_gb=32)
scenario("Normal month: 90,000 orders", orders=NORMAL_ORDERS,
         built_in=NORMAL_ORDERS * actions(ITEMS) + 30 * ACTIONS_PER_REPORT,
         executions=NORMAL_ORDERS * function_calls(ITEMS) + 30, reports=30,
         sql_vcore_hours=HOURS_PER_MONTH * SQL_AVERAGE_VCORES, sql_gb=32)
scenario("Campaign: 100,000 orders in one hour", orders=CAMPAIGN_ORDERS,
         built_in=CAMPAIGN_ORDERS * actions(ITEMS), executions=CAMPAIGN_ORDERS * function_calls(ITEMS),
         reports=0, sql_vcore_hours=4, sql_gb=0)

print("\n### Supporting numbers\n")
print(f"SQL average vCores while online: {SQL_AVERAGE_VCORES:.3f}")
print(f"SQL month at 0.5 / 1 vCore: {365 * SQL_VCORE_HOUR:.2f} / {730 * SQL_VCORE_HOUR:.2f}")
print(f"SQL free allowance lasts: {FREE_SQL_VCORE_SECONDS / 3600 / SQL_AVERAGE_VCORES:.1f} hours online")
print(f"GB-s per execution: {GB_SECONDS_PER_EXECUTION:.3f}; log KB per order: {LOG_KB_PER_ORDER:.1f}")
print(f"Orders a day until the 0.1 GB log cap: {100_000 / LOG_KB_PER_ORDER:.0f}")

ws1 = HOURS_PER_MONTH * (STANDARD_VCPU_HOUR + 3.5 * STANDARD_GIB_HOUR)
per_order = actions(ITEMS) * BUILT_IN_ACTION
print(f"Standard WS1 a month: {ws1:.2f}; built-in actions per order: {per_order:.6f}")
print(f"Break-even: {ws1 / per_order:,.0f} orders a month, {ws1 / per_order / 30:,.0f} a day")

per_second = CAMPAIGN_ORDERS / 3600
per_5_min = CAMPAIGN_ORDERS / 12
print(f"\nCampaign: {per_second:.1f} orders/s, {per_5_min:,.0f} per 5 min")
for n in (1, 2, 3):
    a = actions(n)
    print(f"{n} item(s): {a} actions, {CAMPAIGN_ORDERS * a:,}/h, {per_5_min * a:,.0f} per 5 min, "
          f"limit 100,000 = {100_000 / a / 300:.1f} orders/s = {CAMPAIGN_ORDERS / (100_000 / a * 12):.2f} h")
calls = function_calls(ITEMS) * per_second
print(f"Function calls: {calls:.0f}/s; time per call with 40 slots: {40 / calls * 1000:.0f} ms; "
      f"slots at 47 ms: {calls * 0.04747:.1f}; CPU per call: {2.5 / calls * 1000:.1f} ms")
print(f"Database transactions: {9 * per_second:.0f}/s, {1000 / (9 * per_second):.1f} ms of one vCore each")
print(f"One product in every order: {1 / per_second * 1000:.0f} ms per reservation")
print(f"Queue, 30 runs at once of 2.5 s: {30 / 2.5:.0f} orders/s, {CAMPAIGN_ORDERS / 12 / 3600:.1f} h, "
      f"{30 / 2.5 * 300 * 23:,.0f} actions per 5 min")
print(f"AWS Standard, 23 transitions: {CAMPAIGN_ORDERS * 23 * 0.000025:.2f} USD")
