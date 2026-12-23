# Shared by the other scripts: source it, do not run it.
set -euo pipefail

export AZURE_CORE_COLLECT_TELEMETRY=0
export AZURE_EXTENSION_USE_DYNAMIC_INSTALL=no

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DEPLOYMENT="order-workflows"
LOCATION="francecentral"
RESOURCE_GROUP="rg-order-workflows"
PYTHON="$ROOT/functions/.venv/bin/python"

fail() {
  echo "ERROR: $*" >&2
  exit 1
}

mask() { # Hide subscription, tenant and object IDs in printed output.
  sed -E 's/[0-9a-fA-F]{8}(-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}/<guid>/g'
}

infra_output() { # name of an output of infra/main.bicep
  az deployment sub show --name "$DEPLOYMENT" --query "properties.outputs.$1.value" -o tsv
}

require_python() {
  [ -x "$PYTHON" ] || fail "Create functions/.venv and install functions/requirements-dev.txt first."
}
