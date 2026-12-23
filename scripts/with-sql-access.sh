#!/usr/bin/env bash
# Open the SQL firewall for this computer, run a command, then close it again.
# The command gets SQL_CONNECTION_STRING, which signs in as the az CLI user.
# Usage: scripts/with-sql-access.sh <command> [arguments]
source "$(dirname "$0")/common.sh"
[ $# -gt 0 ] || fail "No command given."

SERVER="$(infra_output sqlServerName)"
DATABASE="$(infra_output databaseName)"
RULE="temporary-client-$$"

close_firewall() {
  az sql server firewall-rule delete --resource-group "$RESOURCE_GROUP" --server "$SERVER" \
    --name "$RULE" --output none || echo "WARNING: delete firewall rule $RULE manually." >&2
}

IP="$(curl -fsS --max-time 15 https://api.ipify.org)"
[[ "$IP" =~ ^[0-9]+(\.[0-9]+){3}$ ]] || fail "Could not find the public IPv4 address."
trap close_firewall EXIT
az sql server firewall-rule create --resource-group "$RESOURCE_GROUP" --server "$SERVER" \
  --name "$RULE" --start-ip-address "$IP" --end-ip-address "$IP" --output none

export SQL_CONNECTION_STRING="Server=tcp:$SERVER.database.windows.net,1433;Database=$DATABASE;Authentication=ActiveDirectoryDefault;Encrypt=yes;"
"$@"
