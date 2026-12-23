#!/usr/bin/env bash
# Deploy infra/main.bicep. Safe to run again.
# Usage: scripts/deploy-infra.sh --what-if   Preview only, changes nothing.
#        scripts/deploy-infra.sh             Create or update the resources.
source "$(dirname "$0")/common.sh"

# Personal values come from the signed-in user and are never written to a file.
ADMIN_OBJECT_ID="$(az ad signed-in-user show --query id -o tsv)"
ADMIN_LOGIN="$(az ad signed-in-user show --query userPrincipalName -o tsv)"
export ADMIN_OBJECT_ID ADMIN_LOGIN

arguments=(--name "$DEPLOYMENT" --location "$LOCATION"
  --parameters "$ROOT/infra/main.example.bicepparam")

case "${1:-}" in
  --what-if)
    az deployment sub what-if "${arguments[@]}" --no-pretty-print -o json |
      mask | sed "s/${ADMIN_LOGIN//./\\.}/<admin-login>/g"
    exit
    ;;
  "") ;;
  *) fail "Unknown option: $1" ;;
esac

# If the free SQL offer is refused, this fails. Do not remove useFreeLimit to get past it.
az deployment sub create "${arguments[@]}" --query properties.provisioningState -o tsv

free="$(az sql db show --resource-group "$RESOURCE_GROUP" --server "$(infra_output sqlServerName)" \
  --name "$(infra_output databaseName)" \
  --query "join(' ', [to_string(useFreeLimit), freeLimitExhaustionBehavior])" -o tsv)"
[ "$free" = "true AutoPause" ] || fail "The database is NOT on the free offer ($free). Delete it now."
echo "SQL free offer: active, auto-pause on exhaustion."
