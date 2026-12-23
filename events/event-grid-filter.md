# Event rule: which uploads start the order workflow

The trigger of [order-processing.json](../workflows/order-processing.json) creates this Event Grid subscription on the data storage account when the workflow is deployed. It signs in with the user-assigned managed identity of the Logic Apps.

| Filter | Value |
|---|---|
| Event type | `Microsoft.Storage.BlobCreated` |
| Subject begins with | `/blobServices/default/containers/orders/blobs/incoming/` |
| Subject ends with | `.json` |

All three must match. Event Grid filters before delivery, so a file that does not match starts no run and costs no workflow actions.

| Uploaded file | Starts a run? | Reason |
|---|---|---|
| `orders/incoming/T01.json` | Yes | All three match |
| `orders/incoming/T01.txt` | No | Wrong suffix |
| `orders/archive/T01.json` | No | Wrong folder |
| `reports/2026/12/25/report.json` | No | Wrong container |

`BlobCreated` also fires when an existing file is replaced. That starts a new run, and register-order then finds the duplicate order number.

## No recursion

A workflow that writes to the place it listens to would trigger itself forever. This cannot happen here, for two independent reasons:

1. **Filter.** The order workflow writes no blobs. The report workflow writes to the separate `reports` container, which the prefix excludes.
2. **Permission.** The Logic Apps identity can write only to `reports`. It has no write access to `orders`.

## Duplicate events

Event Grid delivers each event at least once, so the same event can start two runs. Only the first run can register the order number. The second one stops as a duplicate.

## The same rule in AWS EventBridge

```json
{
  "source": ["aws.s3"],
  "detail-type": ["Object Created"],
  "detail": {
    "bucket": { "name": ["orders"] },
    "object": { "key": [{ "wildcard": "incoming/*.json" }] }
  }
}
```

| Event Grid | EventBridge |
|---|---|
| Event subscription | Rule |
| `includedEventTypes` | `detail-type` |
| `subjectBeginsWith`, container part | `bucket.name` |
| `subjectBeginsWith` folder and `subjectEndsWith` | `object.key` pattern |
| Webhook of the Logic App | Target: the state machine |
| Role of the managed identity | IAM role of the rule |
