#!/usr/bin/env bash
# Deploy the Logic App workflows. Run it after deploy-infra, db-init and deploy-functions.
# Usage: scripts/deploy-workflows.sh [--what-if] [order|report]
#   Without a name, both are deployed. The report workflow is always deployed disabled.
source "$(dirname "$0")/common.sh"

what_if=false
if [ "${1:-}" = "--what-if" ]; then
  what_if=true
  shift
fi
case "${1:-both}" in
  order) templates=(workflows) ;;
  report) templates=(report-workflow) ;;
  both) templates=(workflows report-workflow) ;;
  *) fail "Unknown option: $1" ;;
esac

parameters=("functionAppName=$(infra_output functionAppName)"
  "dataStorageName=$(infra_output dataStorageName)")

for template in "${templates[@]}"; do
  arguments=(--resource-group "$RESOURCE_GROUP" --name "$template"
    --template-file "$ROOT/infra/$template.bicep" --parameters "${parameters[@]}")
  if $what_if; then
    az deployment group what-if "${arguments[@]}" --no-pretty-print -o json | mask
  else
    az deployment group create "${arguments[@]}" --query properties.provisioningState -o tsv
  fi
done
