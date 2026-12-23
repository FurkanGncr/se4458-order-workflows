#!/usr/bin/env bash
# Deploy the Logic App workflows. Run it after deploy-infra, db-init and deploy-functions.
# Usage: scripts/deploy-workflows.sh [--what-if]
source "$(dirname "$0")/common.sh"

arguments=(--resource-group "$RESOURCE_GROUP" --name workflows
  --template-file "$ROOT/infra/workflows.bicep"
  --parameters "functionAppName=$(infra_output functionAppName)"
  "dataStorageName=$(infra_output dataStorageName)")

case "${1:-}" in
  --what-if) az deployment group what-if "${arguments[@]}" --no-pretty-print -o json | mask ;;
  "") az deployment group create "${arguments[@]}" --query properties.provisioningState -o tsv ;;
  *) fail "Unknown option: $1" ;;
esac
