# Cloud deployment runbook (not executed or certified in Azure)

The ADF template and automation scripts are designed for a small, isolated proof of concept. Verify service API compatibility and your organization's network/security policies before deployment. A working Azure subscription, data factory, integration runtime, storage and dedicated SQL pool are required. A dedicated pool and storage can incur charges: set a budget, pause compute when idle, and clean up only resources you own. Do not run these commands against production.

## 1. Prerequisites and security

- Provision or select an isolated **Azure Data Factory**, enable its system-assigned managed identity.
- Select or provision a hierarchical namespace-enabled **ADLS Gen2** storage account and a filesystem such as `migration`.
- On a host that can reach SQL Server, install and register a **self-hosted ADF integration runtime**. Verify its online status. Use a least-privilege source read-only account.
- Provision an isolated **Synapse dedicated SQL pool**. Enable workload access for ADF and grant only the required permissions. Use a dedicated test database/pool, not serverless SQL.
- Grant the ADF and Synapse workspace managed identities the necessary ADLS access scoped to this filesystem/container. For the lab the usual roles are Storage Blob Data Contributor for ADF writes and Storage Blob Data Contributor for the Synapse SQL server/workspace identity as required by Microsoft's ADLS Gen2 connector prerequisites for managed-identity COPY. Review the documented RBAC scope and restrict it to this isolated filesystem. Honor hierarchical namespace ACLs where applicable.
- Grant the operator/workload identity that runs the Python adapter permission to download raw blobs and publish clean/curated blobs. Use a managed identity or `az login` via DefaultAzureCredential; avoid account keys.
- Set Azure private endpoints, virtual networks/firewalls, private DNS and self-hosted IR routing as required. Do not make production resources public.
- Install Azure CLI with its datafactory extension, Python 3.10+, SQL Server ODBC Driver 18 and dependencies:
  ```bash
  az extension add --name datafactory
  python -m pip install -r requirements-cloud.txt
  ```
- For SQL connection strings, use a secret store or protected parameters. No actual secrets belong in the repository. In a production setup use Key Vault references or approved Entra-based authentication rather than persisted SQL passwords.

## 2. Create source and target tables

Execute `cloud/sql/01_source_sqlserver.sql` against an empty disposable SQL Server database and `cloud/sql/02_synapse_dedicated.sql` against an empty dedicated pool. SQL Server can be populated with more synthetic test rows for a realistic performance evaluation. Freeze writes or extract from a consistent source snapshot throughout the export and verification; this demo is not transactionally consistent during concurrent source updates.

The target tables must be empty before the full load. The scripts never truncate or delete them automatically.

## 3. Deploy ADF assets

The checked-in generated ARM template deploys linked services, parameterized datasets and two pipelines **into an existing factory**. Its SQL source uses the existing named self-hosted integration runtime; the Lake linked service uses ADF managed identity; both database linked services use the recommended server/database properties with TLS required and secure password parameters.

Prepare an ARM parameters file outside the repository in a protected directory. Example placeholder structure (replace through your secret management workflow):

```json
{
  "$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
  "contentVersion": "1.0.0.0",
  "parameters": {
    "factoryName": {"value": "EXISTING_FACTORY"},
    "selfHostedIntegrationRuntime": {"value": "EXISTING_SELF_HOSTED_IR"},
    "sqlServerHost": {"value": "SQLSERVER_HOST"},
    "sqlServerDatabase": {"value": "SQLSERVER_DATABASE"},
    "sqlServerUser": {"value": "READ_ONLY_SQL_USER"},
    "sqlServerPassword": {"value": "<secret from protected store>"},
    "storageDfsUrl": {"value": "https://ACCOUNT.dfs.core.windows.net"},
    "fileSystem": {"value": "migration"},
    "synapseHost": {"value": "WORKSPACE.sql.azuresynapse.net"},
    "synapseDatabase": {"value": "DEDICATED_POOL"},
    "synapseUser": {"value": "WAREHOUSE_LOAD_USER"},
    "synapsePassword": {"value": "<secret from protected store>"}
  }
}
```

Validate and inspect the incremental deployment before deploying:

```bash
az deployment group validate --resource-group "$AZURE_RESOURCE_GROUP" \
  --template-file cloud/adf/template.json --parameters @"$PROTECTED_PARAMS"
az deployment group what-if --resource-group "$AZURE_RESOURCE_GROUP" \
  --template-file cloud/adf/template.json --parameters @"$PROTECTED_PARAMS"
az deployment group create --resource-group "$AZURE_RESOURCE_GROUP" \
  --template-file cloud/adf/template.json --parameters @"$PROTECTED_PARAMS" --mode Incremental
```

Test linked service connectivity in ADF Studio. Inspect the pipeline's dynamic mappings and storage path. Confirm the dedicated pool's COPY command can read ADLS using the configured identity. Use synthetic data only. The template hasn't undergone ARM service-side validation, integration runtime testing, or a live COPY execution here.

## 4. Run a new snapshot

Supply these environment variables (set connection strings via secure mechanism, not command history):

| Variable | Example purpose |
|---|---|
| AZURE_RESOURCE_GROUP | Existing resource group |
| ADF_NAME | Existing data factory |
| ADLS_DFS_URL | https://ACCOUNT.dfs.core.windows.net |
| ADLS_FILESYSTEM | migration |
| RUN_ID | New immutable ID, e.g. 20261222-test01 |
| SQLSERVER_ODBC_CONNECTION | Read-only SQL Server ODBC connection string |
| SYNAPSE_ODBC_CONNECTION | Dedicated pool ODBC connection string |

Run from the project root:

```bash
bash scripts/run_azure.sh
```

Sequence:

1. Confirm the target dimensional/fact tables are empty.
2. ADF `ExportSqlServerToRaw` copies the four source tables sequentially to `raw/RUN_ID/TABLE.csv` with explicit column maps and status polling.
3. The operator-run Python adapter downloads the four files; trims text, validates dates and exact decimals, uses integer cents and schema maps; generates clean files, checks per-column hashes, and creates month-partitioned curated fact exports in the lake.
4. Adapter uploads clean and curated data with overwrite disabled, then writes the curated validation manifest **last**. Never treat a run without this manifest as complete.
5. ADF `LoadCleanToSynapse` copies the cleaned CSVs into the warehouse tables with type mappings. An insert retry is disabled to avoid silently duplicating partially loaded rows.
6. Python compares all source and warehouse records using canonical counts, column SHA-256 and representative samples. Run `04_quality_checks.sql` separately and require all checks to equal zero before promoting the snapshot.

The orchestration script is the coordinator across ADF and the Python transform. The transform is deliberately **not an ADF Mapping Data Flow** or deployed Azure Function; both ADF pipelines are actual Copy activities. For scheduled production operation, run the coordinator in a secure compute job, or package the adapter into an authenticated Function/container job with upstream dependency and timeout handling. No scheduler is enabled by default.

## 5. Benchmark and promotion

Run baseline and optimized queries from `03_synapse_optimize.sql` only after snapshot validation. Execute multiple comparable repetitions with the same dedicated pool size, workload conditions, data, and result-caching policy. Verify identical grouped rows and record median latency, bytes/shuffle, data distribution and storage footprint. The SQL includes labels for retrieving warehouse request telemetry. Record evidence only when actually collected. Do not reuse SQLite percentages as cloud evidence.

The optimization DDL creates separate CTAS tables so baseline data remains intact. If optimized assumptions fail (small tables, data skew or insufficient rows per columnstore rowgroup), revert to or retain baseline and analyze plans rather than claim a reduction.

## 6. Failure handling

- ADF run ID/status is printed; inspect monitored activity errors and actual rows read/written.
- An export/transform failure can leave partial raw or clean data. Preserve the run for diagnosis; use a new run ID for the retry.
- A partial Synapse insert is **not** auto-retried. Inspect and obtain explicit approval for cleaning or recreate an isolated target before replay.
- A source/warehouse mismatch prevents a valid promotion. Inspect field hashes and sample records; compare data snapshots and schema changes.
- Azure operation is not executed here. Deployment parameters and scripts must be configured and tested against your real Azure environment before describing this as a completed cloud migration.

## Official connector references

- [SQL Server connector](https://learn.microsoft.com/en-us/azure/data-factory/connector-sql-server)
- [ADLS Gen2 connector and managed-identity requirements](https://learn.microsoft.com/en-us/azure/data-factory/connector-azure-data-lake-storage)
- [Synapse connector: direct COPY criteria and linked service setup](https://learn.microsoft.com/en-us/azure/data-factory/connector-azure-sql-data-warehouse)
- [ADF Copy activity](https://learn.microsoft.com/en-us/azure/data-factory/copy-activity-overview)
