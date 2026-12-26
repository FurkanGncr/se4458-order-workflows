# Test Results

Official end-to-end run in Azure (`francecentral`), 26 December 2026, 17:12-17:27 UTC. All times are UTC.

**All 13 tests passed.** The database was reset with `database/reset_demo.sql` first. Every order was started only by uploading its file to `orders/incoming/`; every report was started only by its schedule. Order files are in [orders/](orders/) and were run in the order shown with `scripts/run-orders.sh` and its Python script. "Run ID" is the Logic Apps run of `logic-order-processing`, except for T11.

## Summary

| Test | Input file | Expected | Actual | Run ID | Evidence |
|---|---|---|---|---|---|
| T1 Successful order | `T01-confirmed.json` | CONFIRMED, 145.00 | CONFIRMED, 130.00 + 15.00 = **145.00** | 08584033014614629059289078114CU08 | 1 payment attempt; P100 100 -> 98, P200 50 -> 49 |
| T2 Invalid quantity | `T02-invalid-quantity.json` | REJECTED, INVALID_ORDER | As expected | 08584033014523886298630583487CU27 | No checks, reservation or payment ran; stock unchanged |
| T3 Insufficient stock | `T03-insufficient-stock.json` | REJECTED, INSUFFICIENT_STOCK | As expected | 08584033014421199755329161300CU16 | 5 requested, 2 available; no payment row; stock unchanged |
| T4 Blocked customer | `T04-blocked-customer.json` | REJECTED, CUSTOMER_BLOCKED | As expected | 08584033014307124007107121001CU24 | No payment row; stock unchanged |
| T5 Discount, 3 items | `T05-discount.json` | CONFIRMED, 693.00 | CONFIRMED, 770.00 - 77.00 = **693.00** | 08584033014194531251232820861CU26 | 3 `order_items` rows; P100 -2, P200 -1, P300 -2 |
| T6 Payment retry | `T06-payment-retry.json` | CONFIRMED, 80.00, 3 attempts | As expected | 08584033014077074622175037989CU03 | 503, 503, 200; [details](#t6-temporary-payment-failure) |
| T7 Payment declined | `T07-payment-declined.json` | REJECTED, PAYMENT_DECLINED, stock returned | As expected | 08584033013818347232645823203CU04 | `Release_inventory` ran; [details](#t7-declined-payment) |
| T8 Duplicate | `T08-duplicate.json` | Ignored, one payment, stock unchanged | As expected | 08584033013695546671915520849CU08 | [Details](#t8-duplicate-order) |
| T9 Stock after T1-T8 | None | P100 96, P200 47, P300 18, P500 2 | **96, 47, 18, 2** | None (query) | `SELECT product_id, available_qty FROM products` at 17:18:42 |
| T10 Price change | `T10-new-price.json` | ORD-1001 unchanged, ORD-1010 = 30.00 | As expected | 08584033013573904417669547424CU27 | [Details](#t10-price-change) |
| T11 Scheduled report | None (schedule) | Automatic report, equal to the database | As expected | 08584033012253618892620453317CU16 (`logic-scheduled-report`) | [Details](#t11-scheduled-report) |
| T12 Notification failure | `T12-notification-failure.json` | CONFIRMED, notification FAILED, one payment | As expected | 08584033013453999633989712967CU29 | [Details](#t12-notification-failure) |
| T13 Last unit | `T13a-last-unit.json`, `T13b-last-unit.json` | One CONFIRMED, one REJECTED, stock 0 | As expected | a: 08584033013234235343195780809CU13, b: 08584033013234152682285717520CU09 | [Details](#t13-last-unit-race) |

All order runs ended with the run status Succeeded, including rejected orders: a business rejection is not a technical failure.

## Details

### T6: Temporary payment failure

| Attempt | Time | Answer |
|---|---|---|
| 1 | 17:17:59 | 503 |
| 2 | 17:18:05 | 503 |
| 3 | 17:18:15 | 200 |

`payments` has one row for ORD-1006: SUCCEEDED, 80.00, `attempt_count` = 3. Stock was reserved once (P200 48 -> 47). `monitoring/payment-retries.kql` shows the same three answers.

### T7: Declined payment

`Process_payment` returned 402 and was not retried (`attempt_count` = 1). The catch path ran `Release_inventory`. P100 was 96 before and after the test. The order is REJECTED with PAYMENT_DECLINED; the payment row is DECLINED.

### T8: Duplicate order

ORD-1001 was uploaded again under a different file name. The run stopped after the duplicate check. `Process_payment`, `Reserve_inventory` and `Send_notification` have the status Skipped. ORD-1001 is still CONFIRMED with 145.00, one payment row (1 attempt) and one notification. Stock did not change.

### T10: Price change

The price of P100 was set from 25.00 to 30.00 in the database, and then ORD-1010 was uploaded. Query result afterwards:

| Order | Product | Quantity | `unit_price_at_purchase` | Order total |
|---|---|---|---|---|
| ORD-1001 | P100 | 2 | **25.00** | **145.00** |
| ORD-1001 | P200 | 1 | 80.00 | 145.00 |
| ORD-1010 | P100 | 1 | **30.00** | **30.00** |

### T11: Scheduled report

The report workflow was enabled at 17:12:49 with the demo schedule (every 5 minutes, 1 minute after the window ends). No run was started by hand. Every report was compared with the individual order rows of the same window. The rows were read with this query and added up outside the database, so the check does not reuse the query of `generate-report`:

```sql
SELECT order_id, status, total_amount, processed_at FROM dbo.orders WHERE processed_at IS NOT NULL;
```

| Window | Run ID | File created | Report: total / confirmed / rejected / revenue | Database |
|---|---|---|---|---|
| 17:10-17:15 | 08584033015237179787724242734CU02 | 17:16:06 | 0 / 0 / 0 / 0.00 | Equal |
| 17:15-17:20 | 08584033012253618892620453317CU16 | 17:21:00 | **11 / 6 / 5 / 1178.00** | Equal |
| 17:20-17:25 | 08584033009245465214466866009CU00 | 17:26:04 | 0 / 0 / 0 / 0.00 | Equal |
| **Sum** | | | **11 / 6 / 5 / 1178.00** | **Equal: 11 orders in the database** |

- **Automatic start:** the run history names the trigger `Recurrence` for all three runs, started at 17:16:01, 17:21:00 and 17:26:00.
- **Empty windows** produced reports with zeros.
- **No recursion:** the order workflow has 12 runs, one for each of the 12 uploaded files. The last one started at 17:19:22. When this was checked at 17:26:35, no order run and no trigger event had followed the reports of 17:21:00 and 17:26:04.
- **Afterwards** the report workflow was disabled again.

`reports/2026/12/26/report-20261226T172000Z.json`:

```json
{
  "periodStart": "2026-12-26T17:15:00Z",
  "periodEnd": "2026-12-26T17:20:00Z",
  "totalProcessedOrders": 11,
  "successfulOrders": 6,
  "rejectedOrders": 5,
  "totalRevenue": "1178.00",
  "generatedAt": "2026-12-26T17:21:00Z"
}
```

### T12: Notification failure

`Send_notification` was called three times (17:19:02, 17:19:07 and a final attempt) and failed each time with 503. `Note_notification_failure` ran, and the run still ended as Succeeded. ORD-1012 is CONFIRMED with 80.00 and `notification_status` = FAILED. It has exactly one payment row: SUCCEEDED, 1 attempt.

### T13: Last unit race

Both files were uploaded together; both runs started at 17:19:22. P600 had 1 unit.

| Order | Result | Payment |
|---|---|---|
| ORD-1013 | CONFIRMED, 150.00 | SUCCEEDED |
| ORD-1014 | REJECTED, INSUFFICIENT_STOCK | None |

P600 went from 1 to 0. **ORD-1014 was rejected at the reservation, not in the earlier stock check:** in its run, `Reserve_inventory` and `Set_reason_insufficient_stock` ran, while `Set_reason_from_checks` was skipped. Both orders had seen one available unit, and the conditional update in the transaction let only one of them take it.

## Earlier technical tests (Phases 2 and 3)

These tests ran on 23 December 2026, before the official run. They cover behaviour that T1-T13 do not.

| Test | Date | Result |
|---|---|---|
| Integration tests against Azure SQL (`functions/tests/test_integration.py`) | 23 Dec 2026 | 12 of 12 passed: idempotent steps, simultaneous registration, last unit, simultaneous payments |
| Event filter: `orders/incoming/*.txt`, `orders/archive/*.json`, `reports/*.json` | 23 Dec 2026 | 0 workflow runs in 120 s |
| Technical failure: INSERT permission on `order_items` removed, then restored | 23 Dec 2026 | Run Failed with `Reserve_inventory_failed`; order REJECTED / SYSTEM_ERROR; stock unchanged. Run 08584035402427774908730158906CU08, found by `monitoring/failed-runs.kql` |
| Upload while the database was paused | 23 Dec 2026 | `Register_order` got 503 twice, then succeeded; CONFIRMED, 145.00; run time 67.7 s. Run 08584035434052063483511242822CU31 |

Unit tests on 26 December 2026: 129 passed. The 12 integration tests need a database connection and were skipped in that run.

**Not tested:** the failure path of the report workflow (`Stop_failed_run`). None of its runs failed.
