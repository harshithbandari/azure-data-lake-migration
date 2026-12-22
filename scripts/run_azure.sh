#!/usr/bin/env bash
# Run the staged ADF/Python workflow against your provisioning. No default cloud deploy.
set -euo pipefail
: "${AZURE_RESOURCE_GROUP:?Missing AZURE_RESOURCE_GROUP}"
: "${ADF_NAME:?Missing ADF_NAME}"
: "${ADLS_DFS_URL:?Missing ADLS_DFS_URL}"
: "${ADLS_FILESYSTEM:?Missing ADLS_FILESYSTEM}"
: "${RUN_ID:?Missing RUN_ID (new unique ID)}"
: "${SQLSERVER_ODBC_CONNECTION:?Set source ODBC connection via secret store}"
: "${SYNAPSE_ODBC_CONNECTION:?Set target ODBC connection via secret store}"
[[ "${RUN_ID}" =~ ^[a-zA-Z0-9_-]+$ ]] || { echo "Invalid run ID"; exit 1; }
# Guard against loading twice: verify target exists and is empty before raw export.
python - <<'PY'
import os
import pyodbc
from contextlib import closing
with closing(pyodbc.connect(os.environ["SYNAPSE_ODBC_CONNECTION"])) as conn:
    for table in ("dim_customer","dim_product","dim_order","fact_order_line"):
        if conn.cursor().execute(f"SELECT COUNT_BIG(*) FROM dbo.[{table}]").fetchone()[0]:
            raise SystemExit(f"Target {table} is not empty. Use a fresh isolated pool/database.")
PY
run_and_wait(){
    local pipeline="$1" id status
    id=$(az datafactory pipeline create-run --resource-group "$AZURE_RESOURCE_GROUP" \
        --factory-name "$ADF_NAME" --name "$pipeline" --parameters "{\"runId\":\"${RUN_ID}\"}" \
        --query runId -o tsv)
    echo "ADF $pipeline run ID: $id"
    # Upper bound 90 minutes; if operator stops waiting, pipeline can still be running.
    for ((attempt=0;attempt<360;attempt++)); do
        status=$(az datafactory pipeline-run show --resource-group "$AZURE_RESOURCE_GROUP" \
            --factory-name "$ADF_NAME" --run-id "$id" --query status -o tsv)
        case "$status" in
            Succeeded) return 0;;
            Failed|Cancelled|Canceling) echo "ADF run ended: $status" >&2; return 1;;
            *) sleep 15;;
        esac
    done
    echo "Timed out polling. Inspect pipeline $id before re-running." >&2; return 1
}
run_and_wait ExportSqlServerToRaw
python -m scripts.cloud_transform --account-url "$ADLS_DFS_URL" --filesystem "$ADLS_FILESYSTEM" --run-id "$RUN_ID"
run_and_wait LoadCleanToSynapse
python -m scripts.cloud_reconcile --output "runs/cloud-${RUN_ID}-reconciliation.json"
