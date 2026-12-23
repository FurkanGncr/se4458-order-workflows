#!/usr/bin/env bash
# Upload order files and show what the workflow did. The upload is the only trigger:
# this script never starts the workflow itself.
# Usage: scripts/run-orders.sh [--together] [--skip-before] [--delete-blobs] T01 T02 ...
#   T01 selects tests/orders/T01*.json. A path to another file also works.
#   --together     Upload all files at once instead of one after another.
#   --skip-before  Do not read the stock first, so a paused database stays paused.
#   --delete-blobs Delete each uploaded file when its run has ended.
source "$(dirname "$0")/common.sh"
require_python

DATA_STORAGE="$(infra_output dataStorageName)"
SUBSCRIPTION_ID="$(az account show --query id -o tsv)"
export RESOURCE_GROUP DATA_STORAGE SUBSCRIPTION_ID
"$ROOT/scripts/with-sql-access.sh" "$PYTHON" "$ROOT/scripts/run_orders.py" "$@"
