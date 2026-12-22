# Azure Data Lake Migration and Query Optimization

A data-engineering portfolio project demonstrating a **repeatable relational-to-lake migration, reconciliation and query optimization**. The scenario is a retailer consolidating a legacy order system into a governed analytics warehouse.

> **Execution status:** The end-to-end local implementation has been executed and tested on deterministic synthetic data. Azure Data Factory, ADLS Gen2, SQL Server and Synapse deployment assets are provided, but no Azure resources have been provisioned, deployed or benchmarked in this environment. The local run uses SQLite and filesystem-backed CSV; its measured performance improvement is not evidence of Synapse query performance.

## Evidence from a real local execution

The supplied evidence is from the included code, using seed 462, 80,000 generated orders and nine measurements per query variant. Values are machine-dependent.

| Metric | Observed result |
|:--|--:|
| Customer rows | 2,000 |
| Product rows | 300 |
| Order rows | 80,000 |
| Order line rows | 200,229 |
| Total migrated table rows | 282,529 |
| Reconciled tables | 4 of 4 |
| Curated fact partitions | 36 months |
| Baseline query median | 11.0790 ms |
| Indexed query median | 2.4446 ms |
| Measured local median reduction | 77.94% |
| Same result rows before/after | Yes |

- [Run summary](evidence/summary.json)
- [Reconciliation evidence, including column SHA-256 and representative sample rows](evidence/reconciliation.json)
- [Benchmark definition, all timings and both execution plans](evidence/benchmark.json)
- [Month-by-month curated fact manifest](evidence/curated_manifest.json)

## Architecture

```mermaid
flowchart LR
  S[SQL Server retail source] -->|ADF Copy| R[ADLS raw snapshot]
  R -->|Python schema mapping and validation| C[ADLS cleaned snapshot]
  C -->|Partition, enrich and reconcile| P[ADLS curated star exports]
  C -->|ADF Copy| W[Synapse dedicated SQL pool]
  W --> Q[Analytical SQL]
  S --> V[Row counts, column SHA-256, sample comparisons]
  W --> V
  P --> V
```

The local runner exercises the same data boundaries with a generated SQLite source, CSV raw and clean zones, a relational star-like warehouse and partitioned CSV exports. SQL Server and Synapse are represented by separate, platform-specific DDL and ADF assets in `cloud/`.

## Local quickstart

Requirements: Python 3.10+ (3.12 verified). No third-party dependencies, Docker, cloud subscription or credentials are needed for the local demonstration.

```bash
python -m unittest discover -s tests -v
python -m src.migration --output runs/demo --orders 80000 --seed 462 --repeats 9
```

For a quick smoke test, use `--orders 2000 --repeats 3` and a new output path. An existing run path is rejected rather than overwritten.

The runner creates:

```
runs/demo/
  source.sqlite3
  raw/                       # exact exported source fields
  clean/                     # typed/canonical rows
  warehouse.sqlite3          # dimensions + fact
  curated/
    dim_customer.csv
    dim_product.csv
    dim_order.csv
    fact_order_line/
      order_month=2023-01/part-000.csv
      ...
  reconciliation.json
  curated_manifest.json
  benchmark.json
  summary.json
```

Open the generated JSON reports, or inspect the portable warehouse with Python's built-in `sqlite3` library. All synthetic files are generated reproducibly; no personal data or proprietary source extract is used.

## Migration contract

| Source table | Cleaned fields and rules | Warehouse table |
|---|---|---|
| customers | Positive customer ID, trimmed name, uppercase region, ISO date | dim_customer |
| products | Positive product ID, uppercase SKU/category, exact decimal-to-integer-cents conversion | dim_product |
| orders | Positive order/customer IDs, ISO date, uppercase allowed status | dim_order |
| order_lines | Positive order/product IDs, positive line and quantity, exact unit-price cents | fact_order_line |

Source records are never silently dropped. Invalid values, duplicate primary keys, foreign-key errors and unsupported region/status values stop the pipeline. Monetary values are validated at two-decimal precision and represented as integer cents to avoid floating-point rounding drift.

The fact export enriches the line with customer key, order date, region, category and status and partitions by calendar month. Granularity is one sales line per `(order_id, line_number)`. The fact totals in the manifest include all order statuses; the benchmark filters **COMPLETED** orders only.

## Reconciliation and query tuning

For each table the validation step independently reads the source, raw files, clean files and warehouse; each comparison uses:

1. Row counts.
2. A deterministic SHA-256 hash of every column, incorporating the primary key and canonical typed value of each record.
3. First, middle and last key-sorted records.
4. Unique keys, referential integrity and check constraints.

Hashing uses canonical transformations rather than byte-for-byte equality where source representations differ (for example, decimals to cents and case normalization). Tests additionally verify exact expected conversions and detect a deliberately modified clean value.

The measured optimization compares the exact same grouped sales query on the same SQLite data. The query filters a selective seven-day period plus completed status and joins order lines to customer and product dimensions. Before, the engine scans order records; after, it uses a composite index over status, date, order ID and customer ID. The test warms the cache, materializes every result, and records nine samples and median on each side. It checks equality of every grouped result before measuring a reduction.

The Azure-specific optimization experiment includes aligned hash distribution, replicated small dimensions, staged CTAS, clustered columnstore, date partitioning and statistics. Its effectiveness must be measured on the actual dedicated SQL pool; many small partitions or underfilled columnstore rowgroups may hurt performance. See [cloud deployment runbook](docs/cloud_deployment.md) and [data dictionary](docs/data_dictionary.md).

## Azure deployment assets

- ADF ARM template: source SQL Server → raw ADLS, and cleaned ADLS → Synapse snapshot tables.
- Python cloud adapter: downloads raw lake data, performs the tested canonicalization and reconciliation logic, uploads cleaned and partitioned curated layers.
- Azure CLI orchestration script: runs ADF export, then transform, then ADF warehouse load and source-to-Synapse fingerprint verification.
- Source SQL Server schema/sample data, dedicated Synapse warehouse schema, quality gates and optimization SQL.
- Cloud dependencies isolated from the working local demo.

Consult the [cloud deployment runbook](docs/cloud_deployment.md) before using live resources. This is a **full snapshot** migration proof of concept, not a CDC/incremental ingestion service. A real production rollout should add immutable snapshot cut-offs, promoted/active snapshot metadata, enterprise governance, private network connectivity, and alerting.

## Repository guide

| Path | Purpose |
|---|---|
| `src/` | Portable migration, schema, reconciliation and benchmark |
| `tests/` | Regression tests, data-quality failure cases and cloud adapter transformation test |
| `cloud/adf/` | Generated ADF ARM template and generator |
| `cloud/sql/` | SQL Server/Synapse DDL, quality checks and query optimization |
| `scripts/` | Cloud transform, validation and Azure orchestration |
| `evidence/` | Real executed local benchmark and reconciliation evidence |
| `.github/workflows/ci.yml` | GitHub Actions local validation workflow (not yet run on GitHub) |

## Talking through this project

Explain why distributed-warehouse table design differs from OLTP indexing; why a key-dependent column fingerprint catches swapped values that a sum cannot; why cost, data skew and query patterns determine useful partitioning; and how measured local performance differs from a cloud claim.
