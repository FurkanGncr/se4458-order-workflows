# Serverless Order Processing on Azure

SE 4458, Assignment 3 (Group A).

**Author:** Furkan Gencer

An order is a JSON file. Uploading it to Blob Storage starts a workflow that validates the order, checks customer and stock, calculates the total, reserves stock, takes a simulated payment, confirms or rejects the order and notifies the customer. A second workflow runs on a schedule and writes a summary report to Blob Storage.

- **Platform:** the assignment is written for AWS. The instructor allowed Azure for this project and asked for a cost analysis ([below](#cost-analysis)).
- **Services:** two Logic Apps workflows, 11 Python functions, Azure SQL Database, Blob Storage, Event Grid and Azure Monitor. Region: `francecentral`.
- **Status:** deployed. All 13 end-to-end tests passed on 26 December 2026 ([results](tests/TEST_RESULTS.md)).

**Contents:** [Mapping](#aws-to-azure-mapping) · [Requirements](#where-each-requirement-is-implemented) · [Architecture](#architecture) · [Order workflow](#order-processing-workflow) · [Report workflow](#scheduled-report-workflow) · [Database](#database-design-and-selection) · [Assumptions](#business-assumptions-and-design-decisions) · [Deployment](#deployment-instructions) · [Architecture questions](#architecture-questions) · [Cost](#cost-analysis) · [Tests](#test-summary) · [Monitoring](#monitoring) · [Limitations](#known-limitations) · [Cleanup](#cleanup)

## AWS to Azure mapping

| Assignment (AWS) | This project (Azure) |
|---|---|
| Step Functions, Standard Workflow | Logic Apps Consumption (stateful) |
| Step Functions, Express Workflow | Logic Apps Standard, stateless workflow (discussed only) |
| Lambda | Azure Functions (Python 3.12, Flex Consumption) |
| S3 | Blob Storage |
| EventBridge rule | Event Grid subscription with event type and subject filters |
| EventBridge Scheduler | Logic Apps Recurrence trigger |
| RDS | Azure SQL Database (serverless) |
| CloudWatch | Azure Monitor: Log Analytics and Application Insights |
| IAM role | Managed identity and Azure RBAC |
| SQS (discussion only) | Service Bus queue |
| Amazon States Language (JSON) | Workflow Definition Language (JSON) |
| Task / Choice | HTTP action / Condition (`If`) |
| Parallel / Map | Branches with the same `runAfter` / `Foreach` with concurrency |
| Retry / Catch | `retryPolicy` / Scope with `runAfter: [Failed, TimedOut]` |
| Succeed and Fail | `Terminate` with status Succeeded or Failed |

## Where each requirement is implemented

Action names are in [workflows/order-processing.json](workflows/order-processing.json) unless another file is named.

| Requirement | Implementation |
|---|---|
| 5.1 At least five functions | 11 functions, one module each, in [functions/order_functions/](functions/order_functions/) |
| 5.2 Task | `Validate_order`, `Register_order`, `Reserve_inventory` and the other HTTP actions |
| 5.2 Choice | `Is_duplicate_order`, `Is_order_valid`, `Did_all_checks_pass`, `Can_payment_be_taken` and others |
| 5.2 Parallel | `Check_customer` and `Check_each_product` start together inside `Is_order_valid` |
| 5.2 Map | `Check_each_product` runs `Check_product` once per item, up to 10 at a time |
| 5.2 Retry | `retryPolicy` of every HTTP action; T6 shows it on `Process_payment` |
| 5.2 Catch | `Handle_payment_failure`, `Handle_technical_failure`, `Note_notification_failure` |
| 5.2 Termination | `Complete_run`, `Stop_duplicate_order`, `Stop_unreadable_order` (Succeeded); `Stop_failed_run` (Failed) |
| 5.3 Event trigger and filter | Trigger `When_an_order_file_is_uploaded`, explained in [events/event-grid-filter.md](events/event-grid-filter.md) |
| 5.4 Schedule and report | [workflows/scheduled-report.json](workflows/scheduled-report.json); schedule in [infra/report-workflow.bicep](infra/report-workflow.bicep) |
| 5.5 Database | [database/001_schema.sql](database/001_schema.sql), seed data in [database/002_seed.sql](database/002_seed.sql) |
| 5.6 Monitoring | Run history of both workflows and the queries in [monitoring/](monitoring/) |
| 6 Assumptions | [Business Assumptions and Design Decisions](#business-assumptions-and-design-decisions) |
| 7 Tests | Order files in [tests/orders/](tests/orders/), results in [tests/TEST_RESULTS.md](tests/TEST_RESULTS.md) |

## Architecture

![System architecture](docs/architecture.png)

Editable source: [docs/architecture.svg](docs/architecture.svg).

1. An order file is uploaded to `orders/incoming/` in the data storage account.
2. Event Grid filters the event and starts `logic-order-processing`.
3. The workflow calls the functions over HTTPS. The functions read the file and use the database. The workflow itself holds only the order of the steps and the decisions.
4. `logic-scheduled-report` starts on its schedule, calls `generate-report` and writes the result to the `reports` container.
5. Both workflows and all functions send logs to one Log Analytics workspace.

**Security**

- **Identities:** the functions and the Logic Apps each have their own managed identity, with roles at the narrowest working scope ([infra/modules/roles.bicep](infra/modules/roles.bicep)). The functions can only read `orders`; the Logic Apps can only write to `reports`.
- **Database:** Microsoft Entra sign-in only, so there is no SQL password. The Function App user has table permissions only, without DELETE or schema changes ([scripts/db_admin.py](scripts/db_admin.py)).
- **Storage:** public access and account keys are disabled.
- **Function key:** Azure reads it during deployment and passes it to a `SecureString` parameter. The inputs of the actions that use it are hidden in the run history.

## Order processing workflow

The variable `rejectReason` starts empty, and each later stage runs only while it is empty. Every rejection therefore ends at the same `Finalize_order` action.

| Step | Action | Function | Result |
|---|---|---|---|
| 1 | `Validate_order` | validate-order | Reads and validates the file. No readable order number: the run stops |
| 2 | `Register_order` | register-order | Stores the order as `RECEIVED`. Duplicate: the run stops |
| 3 | `Is_order_valid` | | Invalid: reason `INVALID_ORDER` |
| 4a | `Check_customer` | check-customer | In parallel with 4b |
| 4b | `Check_each_product` / `Check_product` | check-product | One call per item, in parallel |
| 5 | `Did_all_checks_pass` | | Joins the branches and sets the reason |
| 6 | `Calculate_total` | calculate-total | Prices, discount, delivery fee |
| 7 | `Reserve_inventory` | reserve-inventory | Takes the stock and stores items and amounts in one transaction |
| 8 | `Process_payment` | process-payment | Simulated charge, with retries |
| 8, catch | `Handle_payment_failure` | release-inventory | Returns the stock and sets the reason |
| 9 | `Finalize_order` | finalize-order | `CONFIRMED` or `REJECTED` |
| 10 | `Send_notification` | send-notification | A failure does not change the order |

**Retries**

| Action | Policy |
|---|---|
| `Process_payment` | Exponential, 3 retries, from 5 s |
| `Send_notification` | Fixed, 2 retries, 5 s |
| `Register_order`, `Generate_report` | Fixed, 8 retries, 15 s: the first database call of a run, and the database may be paused |
| All other HTTP actions | Fixed, 4 retries, 15 s |

Logic Apps retries 408, 429 and 5xx answers, and nothing else.

### HTTP status contract

Every function uses the same status codes ([errors.py](functions/shared/errors.py)), so the workflow can tell a rejection from a fault.

| Status | Meaning | Retried? |
|---|---|---|
| 200 | Completed, **including business results** such as "customer blocked" | No |
| 400 | The request breaks the contract: a bug, not a rejected order | No |
| 402 | Payment permanently declined | No |
| 409 | The order does not exist or is not in the state that this step expects | No |
| 500 | Unexpected error | Yes |
| 503 | Temporary failure | Yes |

**Every step can be repeated.** Work that is already done returns its earlier result instead of running again: stock is taken and returned once, and a payment is charged once.

The functions are called with HTTP actions, not with the built-in Azure Functions action, because the documentation of that action does not cover Python apps on Flex Consumption.

**Technical failures.** Steps 1-9 are in the scope `Process_order`. If it fails, `Handle_technical_failure` finds the failed step. If this run had registered the order, it returns the stock and rejects the order with `SYSTEM_ERROR`. The run then ends as Failed with a code such as `Reserve_inventory_failed`.

## Scheduled report workflow

`Recurrence` → `Generate_report` → `Store_report` → `Complete_run`, or `Stop_failed_run` after a failure.

- **Content:** period, processed, successful and rejected orders, revenue, and generation time.
- **File:** `reports/yyyy/MM/dd/report-<periodEnd>.json`. The name depends only on the period, so a repeated write replaces the same file.
- **Demo schedule:** every 5 minutes, 1 minute after the window ends. This is what was deployed and tested (T11).
- **Daily schedule:** 00:05 Istanbul time, for the whole previous day. It is available as a parameter but was never deployed.
- **State:** disabled, except while testing or recording.

## Database design and selection

| Table | Key | Content |
|---|---|---|
| `customers` | `customer_id` | Name, e-mail, status `ACTIVE` or `BLOCKED` |
| `products` | `product_id` | Name, current price, available quantity (`CHECK >= 0`) |
| `orders` | `order_id` | Status, reject reason, amounts, delivery, notification status, run ID, processing time |
| `order_items` | `order_id`, `product_id` | Quantity, **unit price at the time of purchase**, line total |
| `payments` | `order_id` | Status, amount, attempt count, last error |
| `notifications` | `notification_id` | Type and message of each notification sent |

```
RECEIVED -> RESERVED -> PAID -> CONFIRMED
RECEIVED -> REJECTED
RESERVED -> RELEASED -> REJECTED
```

**Why a relational database:** one order changes several rows that must change together: stock of each product, order items, amounts and status. Azure SQL does this in one transaction. Constraints add a second line of defence: the primary key on `orders` stops duplicates, the primary key on `payments` allows one payment row per order, and stock cannot become negative. The report is one aggregate query on an index. Question 2 covers the behaviour under load.

## Business Assumptions and Design Decisions

Items 1-19 are business rules. Items 20-22 are technical decisions that affect behaviour.

### 1. What is a valid order?

- **Scenario:** the assignment gives one sample order and no validation rules.
- **Decision:** `orderId` is `ORD-` and 1-20 digits; `customerId` is `CUST-` and 1-20 digits; 1-50 items; `productId` has 1-50 characters without spaces; quantity is a whole number from 1 to 100; no product twice; payment is `CREDIT_CARD` or `DEBIT_CARD`; delivery is `STANDARD` or `EXPRESS`. Unknown extra fields are ignored.
- **Reason:** clear limits stop bad data early. Text such as `"2"` is not converted to a number, because guessing could change an order.
- **Implementation:** `OrderFile` in [models.py](functions/shared/models.py), [validate_order.py](functions/order_functions/validate_order.py), action `Is_order_valid`.
- **Limitations:** an order for more than 100 units of a product must be split. Invalid fields are stored as `NULL`, so their original values are only in the file.

### 2. The order number cannot be read

- **Scenario:** the file is not JSON, has no usable `orderId`, or was deleted before it was read.
- **Decision:** log the file name and stop. Nothing is stored.
- **Reason:** without an order number there is no key to store the order under.
- **Implementation:** `Is_order_id_readable` and `Stop_unreadable_order`; log outcome `ORDER_ID_UNREADABLE`.
- **Limitations:** these files are not in the database or the reports. They can be found only in the logs.

### 3. Unknown customer or product

- **Scenario:** the order is well formed but refers to a customer or product that does not exist.
- **Decision:** reject with `CUSTOMER_NOT_FOUND` or `PRODUCT_NOT_FOUND`. If several checks fail, customer reasons come first, then a missing product, then stock.
- **Reason:** a fixed priority gives the same result whichever parallel check finishes first.
- **Implementation:** `Check_customer`, `Summarize_product_checks`, `Set_reason_from_checks`. `orders.customer_id` has no foreign key, so the rejected order can still be stored.
- **Limitations:** only one reason is stored, even if several apply.

### 4. Discount, delivery fee and rounding

- **Scenario:** it is not stated whether exactly $500 gets the discount, or whether the fee is discounted.
- **Decision:** 10% discount only above $500.00. The $15 express fee is added after the discount. Amounts are rounded half up to two decimals.
- **Reason:** "above $500" excludes $500.00. Delivery is a service charge, not part of the goods.
- **Implementation:** `compute_totals` in [calculate_total.py](functions/order_functions/calculate_total.py), with `Decimal` and never `float`.
- **Limitations:** the limits are constants in the code, so changing them needs a deployment.

### 5. When is stock updated?

- **Scenario:** stock could be reduced before or after the payment.
- **Decision:** reserve it before the payment and return it if the payment fails.
- **Reason:** the other order could charge a customer for a product that is already gone.
- **Implementation:** `Reserve_inventory`, then `Release_inventory` in `Handle_payment_failure`.
- **Limitations:** during payment retries the stock is held, so another customer can be rejected although the first payment fails later.

### 6. Price changes

- **Scenario:** a product price changes during or after an order.
- **Decision:** the price read by `Calculate_total` is final and is stored with the order.
- **Reason:** completed orders must not change.
- **Implementation:** `order_items.unit_price_at_purchase` and the amounts in `orders`, written by [reserve_inventory.py](functions/order_functions/reserve_inventory.py). Tested in T10.
- **Limitations:** a price change in the short time between calculation and reservation is not applied to that order.

### 7. Two orders for the last unit

- **Scenario:** two runs see one available unit at the same time.
- **Decision:** one order gets it; the other is rejected with `INSUFFICIENT_STOCK`.
- **Reason:** stock must never be sold twice.
- **Implementation:** a conditional `UPDATE` in the transaction of `Reserve_inventory`. Tested in T13.
- **Limitations:** the winner is the first to reach the database, not necessarily the first to upload. There is no waiting list and no partial delivery.

### 8. Temporary and permanent payment failures

- **Scenario:** some failures disappear on their own, others do not.
- **Decision:** 503 is temporary and retried up to 3 times. 402 is permanent. If all retries fail, the order is rejected.
- **Reason:** retrying a declined card is useless, and an order cannot stay open forever.
- **Implementation:** `retryPolicy` of `Process_payment`; `Set_reason_payment_failed` stores `PAYMENT_DECLINED` or `PAYMENT_UNAVAILABLE`. Tested in T6 and T7.
- **Limitations:** a provider outage longer than the retries rejects good orders. The `PAYMENT_UNAVAILABLE` path was not run end to end.

### 9. Payment succeeds, a later step fails

- **Scenario:** the customer has paid, but the order cannot be confirmed.
- **Decision:** retry the confirmation. If it still fails, the order stays `PAID` for manual review. It is never charged again and never rejected.
- **Reason:** the customer has paid, so an automatic rejection would be wrong.
- **Implementation:** 4 retries on `Finalize_order`; the state checks in [finalize_order.py](functions/order_functions/finalize_order.py) and [release_inventory.py](functions/order_functions/release_inventory.py) refuse to reject or release a paid order. If only the payment response was lost, `Did_payment_succeed_after_all` continues to confirmation.
- **Limitations:** nobody is alerted, and there is no automatic repair. The state checks passed the integration tests, but this failure was not caused in a full workflow run.

### 10. Duplicate orders

- **Scenario:** the same order is uploaded twice, or one event is delivered twice.
- **Decision:** the same `orderId` is a duplicate, even with different content or if the first order was rejected. The first one counts.
- **Reason:** the order number is the only identifier that the customer controls.
- **Implementation:** the primary key of `orders`. [register_order.py](functions/order_functions/register_order.py) compares the stored run ID, so a retry of the same run is not mistaken for a duplicate. `Stop_duplicate_order` ends the run. Tested in T8.
- **Limitations:** a corrected order needs a new order number.

### 11. Notification failure

- **Scenario:** the order is complete, but the customer cannot be notified.
- **Decision:** 2 retries, then continue. The order keeps its status and `notification_status` becomes `FAILED`.
- **Reason:** a message must never affect a paid order.
- **Implementation:** `Send_notification` runs after the order scope; `Note_notification_failure` is its catch. Tested in T12.
- **Limitations:** the message is not sent again later.

### 12. Who is notified?

- **Scenario:** the assignment does not say whether rejected orders are notified.
- **Decision:** confirmed and rejected orders are. If the customer is unknown, the status is `SKIPPED`.
- **Reason:** a customer also needs to know about a rejection.
- **Implementation:** [send_notification.py](functions/order_functions/send_notification.py).
- **Limitations:** the message for a rejected order does not state the reason.

### 13. A rejection is not a failed run

- **Scenario:** a rejected order could be shown as a successful or a failed run.
- **Decision:** business rejections end as Succeeded, with `REJECTED` in the database. Only technical faults end as Failed.
- **Reason:** the list of failed runs then shows only problems that need attention.
- **Implementation:** `Complete_run` and `Stop_failed_run`.
- **Limitations:** rejected orders must be looked up in the database or the report, not in the run list.

### 14. Report period

- **Scenario:** the period is left to the student.
- **Decision:** production: daily at 00:05 Istanbul time for the previous day. Demo: every 5 minutes for the previous 5 minutes. An order belongs to the period in which it was confirmed or rejected.
- **Reason:** a report at 23:00 would miss the last hour. The start is included and the end is not, so no order is counted twice.
- **Implementation:** `report_window` in [generate_report.py](functions/order_functions/generate_report.py), `reportPeriod` in [infra/report-workflow.bicep](infra/report-workflow.bicep).
- **Limitations:** if a scheduled run fails or the workflow is disabled, that period is not reported later.

### 15. No orders in the period

- **Scenario:** nothing was processed.
- **Decision:** write a report with zeros.
- **Reason:** a missing file would look like a failure.
- **Implementation:** `COALESCE` in the query of [generate_report.py](functions/order_functions/generate_report.py). Seen twice in T11.
- **Limitations:** many small files with the 5-minute schedule.

### 16. Currency

- **Scenario:** the assignment uses dollar amounts only.
- **Decision:** all amounts are in USD.
- **Reason:** other currencies would need exchange rates, which are outside the assignment.
- **Implementation:** `DECIMAL(10,2)` columns without a currency column.
- **Limitations:** a second currency needs a schema change.

### 17. No notification after a technical failure

- **Scenario:** an order is rejected with `SYSTEM_ERROR`.
- **Decision:** the customer is not notified.
- **Reason:** the cause is in the system, so a person should look at it first.
- **Implementation:** `Send_notification` runs only if `Process_order` succeeded.
- **Limitations:** the customer hears nothing until someone acts, and no alert is configured.

### 18. The order was stored, but the answer was lost

- **Scenario:** `register-order` stores the order, but no answer reaches the workflow, even after all retries.
- **Decision:** the run fails and the order stays `RECEIVED`.
- **Reason:** the run cannot prove that the order is its own. Rejecting it could damage an order of another run.
- **Implementation:** `Did_this_run_register_the_order`.
- **Limitations:** such an order needs manual review.

### 19. Simulated payment and notification

- **Scenario:** real providers are not required, but failures must be shown.
- **Decision:** test values in the order file select the result.

  | Input | Result |
  |---|---|
  | No `paymentToken`, or `tok_success` | Payment succeeds |
  | `tok_transient_failure` | Attempts 1 and 2 return 503, attempt 3 succeeds |
  | `tok_declined` | 402, declined |
  | Any other token | Invalid order |
  | Customer e-mail ends in `@fail.example` | Every notification attempt returns 503 |

- **Reason:** the same input always gives the same result, so tests can be repeated.
- **Implementation:** `simulate_charge` in [process_payment.py](functions/order_functions/process_payment.py). Attempts are counted in `payments.attempt_count`, not in memory. `FAILING_DOMAIN` is in [send_notification.py](functions/order_functions/send_notification.py).
- **Limitations:** test only. A real provider would also need an idempotency key, because its charge would not be part of the database transaction.

### 20. Region: `francecentral`

- **Scenario:** the student subscription allows five regions.
- **Decision:** all resources are in `francecentral`.
- **Reason:** it was the only allowed region where this subscription could create Azure SQL **and** the free SQL offer was listed. In `austriaeast` the offer was missing; in `polandcentral`, `germanywestcentral` and `uaenorth` creating Azure SQL was restricted.
- **Implementation:** `location` in [infra/main.bicep](infra/main.bicep), checked with [scripts/preflight.sh](scripts/preflight.sh).
- **Limitations:** one region, with no failover.

### 21. Function concurrency and scale limit

- **Scenario:** by default, functions can scale far beyond what a small database can serve.
- **Decision:** 512 MB instances, at most 10 of them, 4 requests each: at most 40 requests at once.
- **Reason:** 4 was chosen by measurement ([question 2](#2-database-selection)). The maximum of 40 stays below the 75 concurrent workers of the database.
- **Implementation:** `scaleAndConcurrency` in [infra/modules/function-app.bicep](infra/modules/function-app.bicep).
- **Limitations:** a deliberate upper limit on throughput ([question 4](#4-scalability-100000-files-in-one-hour)).

### 22. Free database offer

- **Scenario:** a student subscription has a small budget.
- **Decision:** use the free offer of Azure SQL and pause when it is used up, instead of paying.
- **Reason:** the project cannot create an unexpected bill.
- **Implementation:** `useFreeLimit` and `freeLimitExhaustionBehavior: 'AutoPause'` in [infra/modules/sql.bicep](infra/modules/sql.bicep).
- **Limitations:** the first order after a pause waits about a minute. When the monthly allowance is used up, the database is unavailable until the next month.

## Deployment instructions

**Requirements**

- An Azure subscription in which you may create resources and assign roles.
- Azure CLI with Bicep (`az bicep install`), Python 3.12, `bash`, `curl` and `zip`. The scripts were run on macOS.
- Azure Functions Core Tools v4 only to run the functions locally. `preflight.sh` reports FAIL without them, but the deployment does not need them.
- The resource providers `Microsoft.Web`, `Logic`, `EventGrid`, `Sql`, `Storage`, `OperationalInsights`, `Insights` and `ManagedIdentity`, registered with `az provider register --namespace <name>`.

**Setup, in this order.** The order trigger needs its role and the functions, so the workflows come last.

```bash
az login
python3.12 -m venv functions/.venv
functions/.venv/bin/pip install -r functions/requirements-dev.txt

scripts/preflight.sh                  # read-only checks
scripts/deploy-infra.sh --what-if     # preview
scripts/deploy-infra.sh               # 1. all resources except the workflows
scripts/db-init.sh                    # 2. schema, seed data, database user
scripts/deploy-functions.sh           # 3. the 11 functions
scripts/smoke-test.sh --connection    # 4. can the functions reach the database?
scripts/deploy-workflows.sh           # 5. both workflows; the report stays disabled
```

No configuration file is needed: the scripts read personal values from the signed-in `az` user. If `db-init.sh` fails with a directory permission error, use `scripts/db-init.sh --use-sid`. If the free SQL offer is refused, `deploy-infra.sh` stops with an error.

**Process an order**

```bash
scripts/run-orders.sh T01             # uploads tests/orders/T01-confirmed.json and shows the result
```

Any `.json` file uploaded to `orders/incoming/` has the same effect. Some scripts open the SQL firewall for your computer and close it again afterwards.

**Schedule**

```bash
scripts/report-schedule.sh enable     # demo: a report every 5 minutes
scripts/report-schedule.sh status
scripts/report-schedule.sh disable    # always turn it off after use
```

For the daily report at 00:05, deploy the report template with other parameters. This was checked with what-if only.

```bash
az deployment group create --resource-group rg-order-workflows --name report-workflow \
  --template-file infra/report-workflow.bicep \
  --parameters functionAppName=<function-app> dataStorageName=<data-storage-account> \
    reportPeriod=DAILY reportState=Enabled
```

Running `scripts/deploy-workflows.sh` again returns to the demo schedule, disabled.

**Tests**

```bash
functions/.venv/bin/python -m pytest functions/tests -q      # unit tests, no Azure needed

# End to end. The first command deletes all orders and restores the demo stock and prices.
scripts/with-sql-access.sh functions/.venv/bin/python scripts/db_admin.py reset
scripts/run-orders.sh T01 T02 T03 T04 T05 T06 T07 T08
scripts/run-orders.sh --together T13a T13b
```

For T10, change the price of P100 to 30.00 in the database before uploading `T10`. `T12` is uploaded like the others.

## Architecture questions

### 1. Workflow selection

**Choice:** Logic Apps Consumption, which is always stateful. It corresponds to Step Functions **Standard**. The counterpart of **Express** is a stateless workflow in Logic Apps Standard.

**Cost logic (source: lecture slides 20-21).** The lecture compares both types for a workflow with 3 steps and 10,000 files. Standard charges every state transition; Express charges every execution plus its duration and memory. Logic Apps Consumption works like Standard: every executed action is billed, including each loop iteration and each retry. Skipped actions are not.

| 10,000 files | Billed units | Calculation |
|---|---|---|
| Lecture, Standard | About 30,000 state transitions | 3 × 10,000 |
| Lecture, Express | 10,000 executions, plus duration and memory | 1 × 10,000 |
| **This project,** 2 items per order | **230,000 actions**, plus 20,000 trigger calls | 23 × 10,000 and 2 × 10,000 |

For this project that is 230,000 × $0.000045 = $10.35 for actions and 20,000 × $0.000145 = $2.90 for the trigger, **$13.25** before free allowances. The number of steps matters: this workflow has almost 8 times as many billed steps as the example.

The lecture recommends Express for short work in high volume, and Standard for long-running processes that must be audited. Orders arrive in high volume, but each one takes a payment and must be traceable, so the second argument weighs more here.

Billed actions per order:

| Case | Billed actions |
|---|---|
| Confirmed order | 21 + number of items + retries |
| T1, 2 items | 23 |
| T6, 1 item and 2 payment retries | 24 |
| T7, declined, with compensation | 26 |
| T8, duplicate | 5 |

This count was checked against the invoice: the runs of 23 December add up to 312 actions, and Azure billed 312.

- **Consequence for cost:** a longer workflow costs more, waiting does not. An order with 2 items costs 23 × $0.000045 = $0.00104 in actions, plus $0.00029 for the trigger.
- **Consequence for design:** duplicates stop after 5 actions, and Event Grid filters files before a run starts.
- **Volume:** a fixed-price Logic Apps Standard plan becomes cheaper at about 182,000 orders a month ([calculation](#logic-apps-consumption-or-standard)).
- **Duration:** runs took about 2 to 18 seconds, and 68 seconds with a paused database. A single order would also fit a stateless workflow with its limit of 5 minutes, so duration did not decide.

**Why stateful:** payment and auditability decided.

- **Payment:** a stateful workflow saves its state after each step. A stateless one keeps it in memory, and an interrupted run is not restored. An interruption between payment and confirmation would leave a paid order that nobody continues.
- **Auditability:** the run history keeps each step, its status and its retries for 90 days. This is how the three payment attempts in T6 and the failed step of a run can be shown. A stateless workflow saves no such history by default.

### 2. Database selection

**Choice:** Azure SQL Database, the counterpart of RDS, because reservation and payment each change several rows that must commit together ([design](#database-design-and-selection)). DynamoDB also has transactions and conditional writes and would scale writes more easily, but the report and the relations between the tables fit SQL better.

**More concurrent functions.** Each running request uses one connection. Without a limit, more instances would mean more connections until the database refuses them.

| Limit | Value |
|---|---|
| Function instances × requests per instance | 10 × 4 = **40 requests, so at most 40 connections in use** |
| Concurrent workers of the 1 vCore database | **75** |
| Concurrent sessions | 30,000 |

- **Headroom:** 40 of 75 workers leaves room for administration and for queries that use more than one worker.
- **Pooling:** the driver `mssql-python` pools connections inside each instance by default. Pools are not shared between instances, so the scale limit protects the database, not the pool.
- **Short transactions:** each function opens one short transaction and calls nothing external inside it ([db.py](functions/shared/db.py)).
- **Overload:** throttling, deadlocks and timeouts become 503, and the workflow retries.

**Measured concurrency.** Four parallel calls, as in the check step of T5, one measurement per setting:

| All four calls finished in | 1 request per instance | 4 requests per instance |
|---|---|---|
| Cold start | 7.07 s | **4.12 s** |
| Immediately afterwards | 3.27 s | **0.38 s** |

With 1, every parallel call needs its own instance, and starting one takes about 3 seconds. The functions mostly wait for the database, so sharing an instance costs little.

**To grow:** more vCores raise the worker limit in proportion (2 vCores: 150, 4 vCores: 300), and the instance limit can then follow. This was not load tested.

### 3. Parallel and sequential steps

| Steps | Execution | Why |
|---|---|---|
| `Check_customer` and `Check_each_product` | **Parallel** | Both need only the validated order, and both only read |
| `Check_product` for each item | **Parallel**, up to 10 | The items do not depend on each other |
| `Validate_order` → `Register_order` | Sequential | The order number must be known before it is stored |
| `Register_order` → checks | Sequential | A duplicate must stop before any other work |
| Checks → `Calculate_total` | Sequential | Prices are needed only for an acceptable order |
| `Calculate_total` → `Reserve_inventory` | Sequential | The reservation stores the prices and the total |
| `Reserve_inventory` → `Process_payment` | Sequential | Nobody is charged for missing stock |
| `Process_payment` → `Finalize_order` | Sequential | Only a paid order may be confirmed |
| `Finalize_order` → `Send_notification` | Sequential | The message states the final result |

- **Join:** `Did_all_checks_pass` waits for both branches.
- **Stock is reserved in one call, not in a parallel loop.** All items must succeed or none. Parallel calls would be separate transactions and could reserve half an order.
- **Different orders** run in parallel. They meet only at the rows of the same product.

### 4. Scalability: 100,000 files in one hour

100,000 orders an hour is **28 per second**, or 8,333 every 5 minutes. The table assumes 2 items per order and an even arrival. **It is a calculation, not a load test.**

| Part | Needed | Limit | Result |
|---|---|---|---|
| Logic Apps, starts | 8,333 per 5 min | 45,000 per 5 min | Enough |
| **Logic Apps, actions** | 23 × 100,000 = 2,300,000 per hour = **191,667 per 5 min** | **100,000 per 5 min** (300,000 in high throughput mode, a preview) | **1.9 times too much** |
| Functions, requests | 10 calls × 28 = 278 per second | 40 at once, so each call may take 144 ms | Average in the tests: 47 ms, but with almost no load |
| Functions, CPU | 278 calls per second | 10 × 0.25 = 2.5 cores, so 9 ms of CPU per call | At risk, not measured |
| Flex Consumption quota | 2.5 cores | 15 cores for a student subscription, or 60 such instances | Not the first limit |
| Database, CPU | 9 transactions × 28 = 250 per second | 1 vCore, so 4 ms each | At risk, not measured |
| Database, workers | At most 40 | 75 | Enough |
| One popular product | One reservation every 36 ms | Its row is locked until commit; `Reserve_inventory` took 42 ms on average | Orders for it would queue |
| Log Analytics | About 17 GB | Cap of 0.1 GB a day | Logs stop after about 600 orders |

**What clogs first: the action limit of Logic Apps.** At 23 actions per order it allows about 14.5 orders per second, half of what is needed. The 100,000 orders would need at least 2,300,000 / 1,200,000 = 1.9 hours. After raising that limit, the functions and the 1 vCore database are next.

Limits read on 26 December 2026: [Logic Apps](https://learn.microsoft.com/azure/logic-apps/logic-apps-limits-and-config), [Flex Consumption](https://learn.microsoft.com/azure/azure-functions/flex-consumption-plan), [Azure SQL](https://learn.microsoft.com/azure/azure-sql/database/resource-limits-vcore-single-databases).

**If all files arrive at once,** the 40 request slots can fill first. Calls then wait or fail with 429 or 503, and all runs retry at similar times. This would lose orders, not only delay them:

- After 4 retries an order is rejected with `SYSTEM_ERROR`.
- If `Register_order` fails after 8 retries, about 2 minutes, the order is not stored at all.

**Improvement with a queue (not implemented).** SQS corresponds to a Service Bus queue. It goes between Event Grid and the workflow:

```
Blob Storage -> Event Grid -> Service Bus queue -> logic-order-processing -> Functions -> SQL
                                     |
                                     +-> dead-letter queue
```

- **Load levelling:** Event Grid fills the queue at any speed, and the workflow takes messages at a fixed speed. With 30 runs at a time of about 2.5 seconds each, that is 12 orders per second and about 83,000 actions per 5 minutes, below the limit. The queue holds the rest. Customers wait longer, but orders are not lost to overload.
- **Time needed:** at the full Logic Apps limit, 2,300,000 actions / 1,200,000 per hour = about **1.9 hours**, the shortest possible time. With the 12 orders per second chosen here, 100,000 / 12 = about **2.3 hours**. The difference is deliberate: this speed uses 83% of the limit and leaves the rest for retries.
- **Safe delivery:** the workflow removes a message only after the order is finished. If a run fails, the message returns to the queue.
- **Dead-letter queue:** after 10 failed deliveries (the default), Service Bus moves the message to the dead-letter queue. An operator can inspect it and send it again. Today, a file that fails at `Register_order` leaves only a failed run.
- **Required code change:** `register-order` recognises a retry by the workflow run ID. A message delivered again starts a **new** run, which would be treated as a duplicate and stop. The check would have to use the event ID and continue from the stored status.

For the full 28 orders per second, the queue is not enough. High throughput mode or several workflows, a larger database and more instances would also be needed.

### 5. Data consistency and reliability

**Two customers, one last unit.** `check-product` is only an early check. The decision is one statement in the transaction of `reserve-inventory`:

```sql
UPDATE products SET available_qty = available_qty - @qty
WHERE product_id = @id AND available_qty >= @qty;
```

The first transaction locks the row. The second waits, then finds 0 units, changes no row and rolls back completely. Items are always updated in `product_id` order, which prevents deadlocks between orders.

**T13 proved this in Azure.** ORD-1013 and ORD-1014 were uploaded together for the last P600, and both saw one available unit. ORD-1013 was confirmed. ORD-1014 was rejected **at the reservation**, not in the earlier check, and was not charged. Stock ended at 0.

**Payment fails after the reservation.** One transaction cannot cover the whole workflow, so a compensating step undoes the reservation. In T7 the payment was declined with 402, `Release_inventory` returned the stock (P100: 96 before and after) and the order was rejected with `PAYMENT_DECLINED`.

**Payment succeeds, a later step fails**

| What fails | What happens |
|---|---|
| The payment response is lost | A retry finds the payment `SUCCEEDED` and does not charge again. If all responses are lost, `Release_inventory` reports the payment and the order continues to confirmation |
| `Finalize_order` | 4 retries. After that the order stays `PAID`: the state checks refuse to release its stock or reject it. The run ends as Failed for manual review |
| `Send_notification` | The order stays `CONFIRMED` and is charged once (T12) |

This works because payment success and the status `PAID` are saved in the same transaction, and every step can be repeated safely. The rules for repeated steps passed the integration tests against Azure SQL. A run that ends with a `PAID` order was not produced in Azure.

**Improvement:** a scheduled check that finds old `PAID` orders and confirms them, plus an alert on failed runs.

## Cost analysis

**Result in USD**

| Scenario | Before free allowances | After | Per order, after |
|---|---|---|---|
| Demo: one run of T1-T13 | 5.05 | **0.004** | 0.0003 |
| Normal month: 90,000 orders | 494.77 | **455.32** | 0.0051 |
| Campaign: 100,000 orders in one hour | 198.81 | **179.46** | 0.0018 |

All calculations are in [docs/cost_analysis.py](docs/cost_analysis.py), which prints the tables below: `python3 docs/cost_analysis.py`.

### Unit prices

Pay-as-you-go prices for `francecentral` in USD, without tax, read on **26 December 2026** from the [Azure Retail Prices API](https://prices.azure.com/api/retail/prices?$filter=armRegionName%20eq%20%27francecentral%27%20and%20serviceName%20eq%20%27Logic%20Apps%27) ([documentation](https://learn.microsoft.com/rest/api/cost-management/retail-prices/azure-retail-prices)). The link shows Logic Apps; the other services use the same query with another `serviceName`.

| Item | Price | Free each month | Price page |
|---|---|---|---|
| Logic Apps, built-in action | 0.000045 | 4,000 actions | [Logic Apps](https://azure.microsoft.com/pricing/details/logic-apps/) |
| Logic Apps, standard connector call | 0.000145 | None | Same |
| Functions Flex Consumption, executions | 0.40 per million | 250,000 | [Functions](https://azure.microsoft.com/pricing/details/functions/) |
| Functions Flex Consumption, compute | 0.000026 per GB-s | 100,000 GB-s | Same |
| Azure SQL serverless, compute | 0.652198 per vCore-hour | 100,000 vCore-s (27.8 vCore-hours), free offer | [Azure SQL](https://azure.microsoft.com/pricing/details/azure-sql-database/single/) |
| Azure SQL, storage | 0.14375 per GB-month | 32 GB, free offer | Same |
| Blob Storage, hot, LRS | 0.059 per 10,000 writes, 0.0047 per 10,000 reads | Not counted here | [Blob Storage](https://azure.microsoft.com/pricing/details/storage/blobs/) |
| Event Grid, operations | 0.06 per 100,000 | 100,000 | [Event Grid](https://azure.microsoft.com/pricing/details/event-grid/) |
| Log Analytics, ingestion | 2.76 per GB | 5 GB | [Azure Monitor](https://azure.microsoft.com/pricing/details/monitor/) |

### Usage per order

| Usage | Value | Source |
|---|---|---|
| Built-in actions | 21 + items + retries | Run history; equals the invoice of 23 December (312) |
| Trigger | 2 connector calls | Invoice: 30 calls for 15 files |
| Function calls | 8 + items | Workflow definition |
| Function compute | 0.60 GB-s per call | Invoice: 101.35 GB-s for 170 calls. Flex bills at least 1 second |
| Database | 0.66 vCores while online | Metric `app_cpu_billed`, 23 December, 21:00-22:00 UTC |
| Event Grid | 2 operations | One event published, one delivered |
| Logs | 169 KB | 26 December: 2.0 MB for 12 orders |

The monthly and campaign scenarios assume 2 items per order and that every order is confirmed. This is slightly too high, because rejected orders use fewer actions.

### Scenario 1: Demo

One run of T1-T13: 12 order files, 3 reports, database online for 1 hour. Actions: 241 for the orders (23 + 13 + 18 + 18 + 24 + 24 + 26 + 5 + 22 + 25 + 22 + 21) + 15 for the reports (3 × 5) = 256.

| Item | Quantity | Before free allowances | After |
|---|---|---|---|
| Logic Apps: built-in actions | 256 | 0.01152 | 0.00000 |
| Logic Apps: trigger (standard connector) | 24 calls | 0.00348 | 0.00348 |
| Logic Apps: run history storage | 15 runs | 0.00007 | 0.00007 |
| Functions: executions | 100 | 0.00004 | 0.00000 |
| Functions: compute | 60 GB-s | 0.00155 | 0.00000 |
| Azure SQL: compute | 0.66 vCore-hours | 0.42957 | 0.00000 |
| Azure SQL: storage | 32 GB-months | 4.60000 | 0.00000 |
| Blob Storage: write and read | 15 + 12 | 0.00009 | 0.00009 |
| Event Grid: operations | 24 | 0.00001 | 0.00000 |
| Log Analytics: ingestion | 0.002 GB | 0.00559 | 0.00000 |
| **Total (USD)** | | **5.05193** | **0.00364** |

Most of the "before" amount is one full month of database storage.

### Scenario 2: Normal month

**Assumption: 3,000 orders a day, 90,000 a month.** The assignment says "thousands of orders every day". One report a day.

- Actions: 90,000 × 23 + 30 reports × 5 = 2,070,150
- Function calls: 90,000 × 10 + 30 = 900,030
- Database: orders arrive all day, so it never pauses: 730 hours × 0.66 vCores = 481 vCore-hours

| Item | Quantity | Before free allowances | After |
|---|---|---|---|
| Logic Apps: built-in actions | 2,070,150 | 93.16 | 92.98 |
| Logic Apps: trigger (standard connector) | 180,000 calls | 26.10 | 26.10 |
| Logic Apps: run history storage | 90,030 runs | 0.42 | 0.42 |
| Functions: executions | 900,030 | 0.36 | 0.26 |
| Functions: compute | 536,577 GB-s | 13.95 | 11.35 |
| Azure SQL: compute | 480.82 vCore-hours | 313.59 | 295.47 |
| Azure SQL: storage | 32 GB-months | 4.60 | 0.00 |
| Blob Storage: write and read | 90,030 + 90,000 | 0.57 | 0.57 |
| Event Grid: operations | 180,000 | 0.11 | 0.05 |
| Log Analytics: ingestion | 15.187 GB | 41.92 | 28.12 |
| **Total (USD)** | | **494.77** | **455.32** |

- **The database is the largest cost,** because it is always online. Depending on load it costs between $238 (0.5 vCores) and $476 (1 vCore) a month. At this volume a provisioned database should be compared.
- **The current settings do not support this scenario.** The free allowance lasts about 42 hours online, and the database then pauses until the next month. The "after" column assumes that paid use beyond the allowance is turned on. The log cap of 0.1 GB a day would be reached after about 600 orders.

### Scenario 3: Campaign

100,000 orders in one hour, calculated as a single event with unused free allowances. **The deployed system cannot process this in one hour** ([question 4](#4-scalability-100000-files-in-one-hour)). The calculation assumes raised limits and a database with 4 vCores, fully used for one hour. The 4 vCores are an estimate.

- Actions: 100,000 × 23 = 2,300,000
- Function calls: 100,000 × 10 = 1,000,000

| Item | Quantity | Before free allowances | After |
|---|---|---|---|
| Logic Apps: built-in actions | 2,300,000 | 103.50 | 103.32 |
| Logic Apps: trigger (standard connector) | 200,000 calls | 29.00 | 29.00 |
| Logic Apps: run history storage | 100,000 runs | 0.47 | 0.47 |
| Functions: executions | 1,000,000 | 0.40 | 0.30 |
| Functions: compute | 596,176 GB-s | 15.50 | 12.90 |
| Azure SQL: compute | 4.00 vCore-hours | 2.61 | 0.00 |
| Azure SQL: storage | 0 GB-months | 0.00 | 0.00 |
| Blob Storage: write and read | 100,000 + 100,000 | 0.64 | 0.64 |
| Event Grid: operations | 200,000 | 0.12 | 0.06 |
| Log Analytics: ingestion | 16.875 GB | 46.57 | 32.77 |
| **Total (USD)** | | **198.81** | **179.46** |

Workflow actions are the largest cost here, followed by logs. Monthly database storage is not included. A Service Bus queue (Standard) would add about $10 a month.

### Logic Apps Consumption or Standard

| | Consumption (used) | Standard, smallest plan (WS1) |
|---|---|---|
| Price model | Per executed action | Fixed: 1 vCPU and 3.5 GB, all month |
| Monthly price | 0 when idle | 730 h × (0.2067 + 3.5 × 0.0148) = **$188.71**, plus storage |
| Built-in actions, normal month | **$92.98** | Included |
| Event Grid trigger | $0.000145 per call | Same price |
| Stateless workflows | No | Yes |

**Break-even:** $188.71 / (23 × $0.000045) = about **182,000 orders a month**, or 6,100 a day. Below that, Consumption is cheaper: the demo costs almost nothing, and the normal month costs half. Above it, Standard is cheaper if one WS1 instance can carry the load, which was not tested.

### Actual cost

Cost Management, read on **26 December 2026 at 17:36 UTC**, for 23-26 December: **$0.00495**.

| Item | USD |
|---|---|
| Logic Apps, connector calls of the trigger (30) | 0.00435 |
| Storage operations | 0.00053 |
| Logic Apps, run history storage | 0.00007 |
| Everything else | 0, within the free allowances |

**Cost data arrives late.** The Logic Apps and Functions usage of the official test run on 26 December was not included yet, so the final amount will be slightly higher.

## Test summary

All 13 tests passed in one run on 26 December 2026. Inputs, run IDs and evidence are in [tests/TEST_RESULTS.md](tests/TEST_RESULTS.md).

| Test | Result |
|---|---|
| T1 Valid order | CONFIRMED, 145.00 |
| T2 Invalid quantity | REJECTED, `INVALID_ORDER` |
| T3 Insufficient stock | REJECTED, `INSUFFICIENT_STOCK` |
| T4 Blocked customer | REJECTED, `CUSTOMER_BLOCKED` |
| T5 Three products, discount | CONFIRMED, 693.00 |
| T6 Temporary payment failure | CONFIRMED after 503, 503, 200 |
| T7 Declined payment | REJECTED, `PAYMENT_DECLINED`, stock returned |
| T8 Duplicate | Ignored; one payment, stock unchanged |
| T9 Stock after T1-T8 | P100 96, P200 47, P300 18, P500 2, as expected |
| T10 Price change | Old order unchanged at 145.00; new order uses 30.00 |
| T11 Scheduled report | 3 automatic reports, equal to the database |
| T12 Notification failure (additional) | CONFIRMED, notification `FAILED`, one payment |
| T13 Last unit (additional) | One CONFIRMED, one REJECTED, stock 0 |

Also run: 129 unit tests, 12 integration tests against Azure SQL, the event filter, a forced technical failure and an upload to a paused database.

## Monitoring

- **Run history** in the Azure portal shows every action, its status and its retries.
- **[failed-runs.kql](monitoring/failed-runs.kql)** lists failed runs and the first failed step. With a longer time range it found the forced failure of 23 December: `Reserve_inventory`, order rejected with `SYSTEM_ERROR`, stock unchanged.
- **[order-path.kql](monitoring/order-path.kql)** shows the full path of one order through workflow and functions.
- **[payment-retries.kql](monitoring/payment-retries.kql)** shows every payment that was tried more than once.

The queries run in the workspace `log-orders` and cover the last 24 hours. Every function log has the order number and the workflow run ID.

**Report workflow logs are missing.** The log setting of `logic-scheduled-report` is enabled, but on 26 December at 17:43 UTC, 17 minutes after its last run, Log Analytics had no row from it. The logs of the order runs of the same period had arrived within about 5 minutes. The three report runs are visible in the run history, and the three `generate-report` calls are in the function logs.

## Known limitations

**Not verified**

- The failure path of the report workflow (`Stop_failed_run`) never ran, because no report run failed.
- The daily schedule at 00:05 was never deployed. It was checked with what-if only; the calculation of its period has unit tests.
- The system was not load tested. The figures in question 4 are calculated.
- `PAYMENT_UNAVAILABLE`, a run that ends with a `PAID` order, and a lost payment response were not produced in a full workflow run.
- The logs of the report workflow had not reached Log Analytics when last checked ([Monitoring](#monitoring)), so `failed-runs.kql` is proven only for the order workflow.

**Behaviour**

- There is no alert on failed runs. Orders that stay `PAID` or `RECEIVED` after a failure need manual review.
- After `SYSTEM_ERROR` the customer is not notified. Failed notifications are not sent again.
- A file without a readable order number is only logged.
- If the database is unavailable for longer than the retries of `Register_order`, the order is not stored.
- The Event Grid subscription has no dead-letter destination. An event that cannot be delivered within 24 hours is lost.
- A report period that was missed is not reported later.
- Payment and notification are simulated.

**Infrastructure**

- The free database pauses after 15 minutes without use, and resuming takes about a minute. When the monthly allowance is used up, it is unavailable until the next month.
- Logs stop for the day at 0.1 GB and need about 5 minutes or more to arrive. The first failed run after logging was enabled never arrived.
- The SQL firewall allows connections from any Azure service. Sign-in still needs an Entra identity with database access. Private endpoints are the production answer.
- One region, without failover.

## Cleanup

Turn off the schedule after each demonstration:

```bash
scripts/report-schedule.sh disable
```

After grading, delete everything. The script lists the resources and asks for the name of the resource group. **This also deletes the database and the run history.**

```bash
scripts/cleanup.sh
```
