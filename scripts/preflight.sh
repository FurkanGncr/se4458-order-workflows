#!/usr/bin/env bash
# Read-only preflight checks before the deployment. Creates, changes and registers nothing.
# Subscription and tenant IDs are masked in the output and never written to disk.
#
# Usage: bash scripts/preflight.sh [region ...]
#   Regions default to those allowed by the subscription's policy assignments.
# Exit code: 0 = no FAIL, 1 = at least one FAIL. WARN and UNKNOWN do not fail.

set -u
export AZURE_CORE_COLLECT_TELEMETRY=0
export AZURE_EXTENSION_USE_DYNAMIC_INSTALL=no   # never install extensions silently

PROVIDERS="Web Logic EventGrid Sql Storage OperationalInsights Insights ManagedIdentity"
PYTHON_VERSION="3.12"
ARM="https://management.azure.com/subscriptions/{subscriptionId}"

WORK="$(mktemp -d "${TMPDIR:-/tmp}/preflight.XXXXXX")" || exit 1
trap 'rm -rf "$WORK"' EXIT
fails=0

mask() {
  sed -E 's/[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}/<guid>/g'
}

report() { # status, check, evidence
  printf '%-8s %-36s %s\n' "$1" "$2" "$3"
  if [ "$1" = FAIL ]; then fails=$((fails + 1)); fi
}

save() { # name, command... : stdout to a file, masked stderr to name.err
  local name="$1"; shift
  "$@" 2>"$WORK/$name.raw" >"$WORK/$name"
  local code=$?
  mask <"$WORK/$name.raw" >"$WORK/$name.err"
  rm -f "$WORK/$name.raw"
  echo "$code" >"$WORK/$name.code"
}

ok() { [ "$(cat "$WORK/$1.code" 2>/dev/null)" = 0 ]; }
first_error() { head -n 1 "$WORK/$1.err" | cut -c1-160; }

check_tool() { # label, required version prefix, command...
  local label="$1" want="$2" out; shift 2
  if ! command -v "$1" >/dev/null 2>&1; then
    report FAIL "$label" "not installed"
  elif ! out="$("$@" 2>&1)"; then
    report FAIL "$label" "$(echo "$out" | head -n 1 | cut -c1-120)"
  else
    out="$(echo "$out" | head -n 1)"
    case "$out" in
      "$want"*) report PASS "$label" "$out" ;;
      *) report FAIL "$label" "found '$out', expected '$want*'" ;;
    esac
  fi
}

echo "== Tools"
check_tool "Azure CLI" "" az version --query '"azure-cli"' -o tsv
check_tool "Bicep (az bicep)" "Bicep CLI" az bicep version
check_tool "Functions Core Tools v4" "4." func --version
check_tool "Python $PYTHON_VERSION" "Python $PYTHON_VERSION" "python$PYTHON_VERSION" --version
check_tool "git" "git version" git --version

echo
echo "== Subscription"
if ! command -v az >/dev/null 2>&1; then exit 1; fi
save account az account show --query '[name, state]' -o tsv
if ! ok account; then
  report FAIL "Signed in" "$(first_error account) (run: az login)"
  exit 1
fi

# Independent read-only queries run together.
save offer az rest --method get --url "$ARM?api-version=2022-12-01" \
  --query '[subscriptionPolicies.quotaId, subscriptionPolicies.spendingLimit]' -o tsv &
save policy az policy assignment list --disable-scope-strict-match \
  --query '[?parameters.listOfAllowedLocations].parameters.listOfAllowedLocations.value[]' -o tsv &
save flex_regions az functionapp list-flexconsumption-locations --query '[].name' -o tsv &
for p in $PROVIDERS; do
  save "rp_$p" az provider show -n "Microsoft.$p" --query registrationState -o tsv &
done
save loc_logic az provider show -n Microsoft.Logic \
  --query "resourceTypes[?resourceType=='workflows'].locations[]" -o tsv &
save loc_sql az provider show -n Microsoft.Sql \
  --query "resourceTypes[?resourceType=='servers/databases'].locations[]" -o tsv &
save loc_eventgrid az provider show -n Microsoft.EventGrid \
  --query "resourceTypes[?resourceType=='systemTopics'].locations[]" -o tsv &
wait

report PASS "Active subscription" "$(paste -sd ' ' "$WORK/account")"
if ok offer; then
  report PASS "Offer / spending limit" "$(paste -sd ' ' "$WORK/offer")"
else
  report UNKNOWN "Offer / spending limit" "$(first_error offer)"
fi

echo
echo "== Resource providers"
for p in $PROVIDERS; do
  state="$(cat "$WORK/rp_$p")"
  if ! ok "rp_$p"; then report UNKNOWN "Microsoft.$p" "$(first_error "rp_$p")"
  elif [ "$state" = Registered ]; then report PASS "Microsoft.$p" "$state"
  else report WARN "Microsoft.$p" "$state"; fi
done

echo
echo "== Regions"
if [ $# -gt 0 ]; then
  regions="$*"
  report INFO "Regions from arguments" "$regions"
elif ! ok policy; then
  report FAIL "Allowed regions" "$(first_error policy)"
  exit 1
elif [ -s "$WORK/policy" ]; then
  regions="$(sort -u "$WORK/policy" | paste -sd ' ' -)"
  report PASS "Allowed regions (policy)" "$regions"
else
  report WARN "Allowed regions" "no location policy found; pass regions as arguments"
  exit $((fails > 0))
fi

for r in $regions; do
  save "py_$r" az functionapp list-flexconsumption-runtimes -l "$r" --runtime python \
    --query '[].version' -o tsv &
done
wait
for r in $regions; do
  save "sql_$r" az rest --method get \
    --url "$ARM/providers/Microsoft.Sql/locations/$r/capabilities?api-version=2023-08-01" \
    --query "[status, length(supportedServerVersions[].supportedEditions[?name=='GeneralPurpose'][].supportedServiceLevelObjectives[?contains(name, 'GP_S_')][])]" \
    -o tsv &
  save "eg_$r" az rest --method get \
    --url "$ARM/providers/Microsoft.Web/locations/$r/managedApis/azureeventgrid?api-version=2016-06-01" \
    --query 'properties.connectionAlternativeParameters.authentication.uiDefinition.schema."x-ms-editor-options".supportedAuthTypes' \
    -o tsv &
done
wait

has_region() { # location file, region: display names are normalised first
  tr -d ' ' <"$WORK/$1" | tr '[:upper:]' '[:lower:]' | grep -qx "$2"
}
check_region() { # label, location file, region
  if ! ok "$2"; then report UNKNOWN "$3: $1" "$(first_error "$2")"
  elif has_region "$2" "$3"; then report PASS "$3: $1" "listed by the provider"
  else report WARN "$3: $1" "not listed by the provider"; fi
}

for r in $regions; do
  if ! ok flex_regions || ! ok "py_$r"; then
    report UNKNOWN "$r: Flex + Python $PYTHON_VERSION" "$(first_error "py_$r")"
  elif has_region flex_regions "$r" && grep -qx "$PYTHON_VERSION" "$WORK/py_$r"; then
    report PASS "$r: Flex + Python $PYTHON_VERSION" "runtime listed"
  else
    report WARN "$r: Flex + Python $PYTHON_VERSION" "not listed"
  fi
  check_region "Logic Apps" loc_logic "$r"
  check_region "Event Grid system topics" loc_eventgrid "$r"
  check_region "Azure SQL Database" loc_sql "$r"
  if [ "$(cat "$WORK/rp_Sql")" != Registered ]; then
    report UNKNOWN "$r: SQL serverless capacity" "needs Microsoft.Sql registration"
  elif ! ok "sql_$r"; then
    report UNKNOWN "$r: SQL serverless capacity" "$(first_error "sql_$r")"
  else
    read -r state count <<<"$(paste -sd ' ' "$WORK/sql_$r" | tr '\t' ' ')"
    if { [ "$state" = Available ] || [ "$state" = Default ]; } && [ "${count:-0}" -gt 0 ]; then
      report PASS "$r: SQL serverless capacity" "$state, $count serverless sizes"
    else
      report WARN "$r: SQL serverless capacity" "status=$state, serverless sizes=${count:-0}"
    fi
  fi
  if ok "eg_$r" && grep -q ManagedServiceIdentity "$WORK/eg_$r"; then
    report PASS "$r: Event Grid connector identity" "ManagedServiceIdentity supported"
  else
    report UNKNOWN "$r: Event Grid connector identity" "$(first_error "eg_$r")"
  fi
done

echo
echo "== Cannot be proven by a read-only query"
report UNKNOWN "Azure SQL free offer" "only confirmed when a database is created with useFreeLimit"
report INFO "Free offer eligibility" "https://learn.microsoft.com/azure/azure-sql/database/free-offer-faq"
report INFO "Event Grid with managed identity" "https://learn.microsoft.com/azure/logic-apps/authenticate-with-managed-identity"
report INFO "Function action limitations" "https://learn.microsoft.com/azure/logic-apps/call-azure-functions-from-workflows"

echo
echo "FAIL count: $fails"
exit $((fails > 0))
