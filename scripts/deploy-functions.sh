#!/usr/bin/env bash
# Package and publish the functions. Safe to run again.
# Packages are installed in Azure (remote build), so they match Linux and not this computer.
source "$(dirname "$0")/common.sh"

APP="$(infra_output functionAppName)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

(cd "$ROOT/functions" &&
  zip -qr "$WORK/app.zip" function_app.py host.json requirements.txt order_functions shared \
    -x '*/__pycache__/*')
az functionapp deployment source config-zip --resource-group "$RESOURCE_GROUP" --name "$APP" \
  --src "$WORK/app.zip" --build-remote true --output none

for _ in $(seq 1 12); do
  count="$(az functionapp function list --resource-group "$RESOURCE_GROUP" --name "$APP" \
    --query 'length(@)' -o tsv)"
  if [ "$count" = 11 ]; then
    echo "Published 11 functions to $APP"
    exit
  fi
  sleep 5
done
fail "Expected 11 functions, found ${count:-0}."
