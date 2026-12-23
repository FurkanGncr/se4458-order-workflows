#!/usr/bin/env bash
# Delete the whole resource group. This cannot be undone.
source "$(dirname "$0")/common.sh"

[ "$(az group exists --name "$RESOURCE_GROUP")" = true ] || fail "$RESOURCE_GROUP does not exist."
echo "This permanently deletes the resource group $RESOURCE_GROUP and everything in it:"
az resource list --resource-group "$RESOURCE_GROUP" --query '[].{Name:name, Type:type}' -o table
echo
read -r -p "Type the resource group name to delete it: " answer
[ "$answer" = "$RESOURCE_GROUP" ] || fail "The name does not match. Nothing was deleted."

az group delete --name "$RESOURCE_GROUP" --yes
echo "Deleted $RESOURCE_GROUP."
