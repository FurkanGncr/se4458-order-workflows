#!/usr/bin/env bash
# Turn the scheduled report workflow on or off, or show its state.
# Turn it off after use: a run every 5 minutes keeps the database awake.
# Usage: scripts/report-schedule.sh enable|disable|status
source "$(dirname "$0")/common.sh"

WORKFLOW="$(az resource show --resource-group "$RESOURCE_GROUP" --name logic-scheduled-report \
  --resource-type Microsoft.Logic/workflows --query id -o tsv)"
URL="https://management.azure.com$WORKFLOW"

case "${1:-}" in
  enable | disable) az rest --method post --url "$URL/$1?api-version=2019-05-01" --output none ;;
  status) ;;
  *) fail "Usage: scripts/report-schedule.sh enable|disable|status" ;;
esac
echo "logic-scheduled-report: $(az rest --url "$URL?api-version=2019-05-01" --query properties.state -o tsv)"
