-- Dedicated SQL pool (not serverless). Create in a NEW disposable dedicated pool.
-- ADF writes into these snapshot tables, then the operator validates and promotes.
-- Dedicated pool supports DISTRIBUTION and clustered columnstore. PK/unique/FK
-- semantics differ from SQL Server: validate keys separately; do not assume enforcement.
CREATE TABLE dbo.dim_customer (
    customer_id int NOT NULL, name nvarchar(100) NOT NULL, region nvarchar(20) NOT NULL, created_date date NOT NULL
) WITH (DISTRIBUTION=REPLICATE, HEAP);
CREATE TABLE dbo.dim_product (
    product_id int NOT NULL, sku nvarchar(20) NOT NULL, category nvarchar(40) NOT NULL, list_price_cents bigint NOT NULL
) WITH (DISTRIBUTION=REPLICATE, HEAP);
CREATE TABLE dbo.dim_order (
    order_id bigint NOT NULL, customer_id int NOT NULL, order_date date NOT NULL, status nvarchar(20) NOT NULL
) WITH (DISTRIBUTION=HASH(order_id), HEAP);
CREATE TABLE dbo.fact_order_line (
    order_id bigint NOT NULL, line_number int NOT NULL, product_id int NOT NULL,
    quantity int NOT NULL, unit_price_cents bigint NOT NULL
) WITH (DISTRIBUTION=HASH(order_id), HEAP);
-- For large volumes, use clustered columnstore on the two hash-distributed tables.
-- Test skew and rowgroup fill first; small sample tables generally benefit from heap.
