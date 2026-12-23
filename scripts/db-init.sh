#!/usr/bin/env bash
# Apply the schema and seed data, and give the Function App identity its permissions.
# Safe to run again.
# Usage: scripts/db-init.sh [--use-sid]
#   --use-sid  Create the user from the identity's client ID, without an Entra lookup.
#              Use it only if the normal way fails with a directory permission error.
source "$(dirname "$0")/common.sh"
require_python

IDENTITY_NAME="$(infra_output functionIdentityName)"
IDENTITY_CLIENT_ID="$(az identity show --resource-group "$RESOURCE_GROUP" --name "$IDENTITY_NAME" \
  --query clientId -o tsv)"
export IDENTITY_NAME IDENTITY_CLIENT_ID

"$ROOT/scripts/with-sql-access.sh" "$PYTHON" "$ROOT/scripts/db_admin.py" init "$@"
