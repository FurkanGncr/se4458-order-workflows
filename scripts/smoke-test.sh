#!/usr/bin/env bash
# Call the deployed functions and compare the results with the expected ones.
# Usage: scripts/smoke-test.sh --connection   One call: can the app reach the database?
#        scripts/smoke-test.sh --parallel     Time four simultaneous checks, twice in a row.
#                                             The first is cold if the app was idle before.
#        scripts/smoke-test.sh                All 11 functions. Needs an empty orders table,
#                                             and resets the demo data at the end.
source "$(dirname "$0")/common.sh"
require_python

FUNCTION_APP="$(infra_output functionAppName)"
DATA_STORAGE="$(infra_output dataStorageName)"
export RESOURCE_GROUP FUNCTION_APP DATA_STORAGE

case "${1:-}" in
  --connection | --parallel) "$PYTHON" "$ROOT/scripts/smoke_test.py" "$1" ;;
  "") "$ROOT/scripts/with-sql-access.sh" "$PYTHON" "$ROOT/scripts/smoke_test.py" ;;
  *) fail "Unknown option: $1" ;;
esac
