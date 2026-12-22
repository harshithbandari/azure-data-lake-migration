-- Dedicated SQL Pool experiment. Run after validation, compare identical result sets.
-- Baseline tables remain intact. Test at realistic volume and inspect distributions.
-- Collocated orders/lines reduce shuffle; replicated small dimensions avoid data movement.
CREATE TABLE dbo.dim_order_optimized
WITH (DISTRIBUTION=HASH(order_id), CLUSTERED COLUMNSTORE INDEX,
      PARTITION(order_date RANGE RIGHT FOR VALUES ('2024-01-01','2025-01-01','2026-01-01')))
AS SELECT order_id,customer_id,order_date,status FROM dbo.dim_order;

CREATE TABLE dbo.fact_order_line_optimized
WITH (DISTRIBUTION=HASH(order_id),CLUSTERED COLUMNSTORE INDEX,
      PARTITION(order_date RANGE RIGHT FOR VALUES ('2024-01-01','2025-01-01','2026-01-01')))
AS SELECT f.order_id,f.line_number,f.product_id,f.quantity,f.unit_price_cents,o.order_date
FROM dbo.fact_order_line f JOIN dbo.dim_order o ON f.order_id=o.order_id;

CREATE STATISTICS orders_date_status ON dbo.dim_order_optimized(order_date,status);
CREATE STATISTICS lines_order_id ON dbo.fact_order_line_optimized(order_id);

-- Baseline query.
SELECT p.category,c.region,SUM(CAST(f.quantity AS bigint)*f.unit_price_cents) AS revenue_cents,COUNT_BIG(*) AS lines
FROM dbo.dim_order o JOIN dbo.fact_order_line f ON o.order_id=f.order_id
JOIN dbo.dim_customer c ON c.customer_id=o.customer_id
JOIN dbo.dim_product p ON p.product_id=f.product_id
WHERE o.order_date>='20250601' AND o.order_date<'20250608' AND o.status='COMPLETED'
GROUP BY p.category,c.region
OPTION (LABEL='migration_baseline');

-- Optimized query: redundant fact date filter enables aligned partition pruning.
SELECT p.category,c.region,SUM(CAST(f.quantity AS bigint)*f.unit_price_cents) AS revenue_cents,COUNT_BIG(*) AS lines
FROM dbo.dim_order_optimized o JOIN dbo.fact_order_line_optimized f ON o.order_id=f.order_id
JOIN dbo.dim_customer c ON c.customer_id=o.customer_id
JOIN dbo.dim_product p ON p.product_id=f.product_id
WHERE o.order_date>='20250601' AND o.order_date<'20250608'
  AND f.order_date>='20250601' AND f.order_date<'20250608' AND o.status='COMPLETED'
GROUP BY p.category,c.region
OPTION (LABEL='migration_optimized');

SELECT request_id,label,status,total_elapsed_time,start_time,end_time
FROM sys.dm_pdw_exec_requests
WHERE label IN ('migration_baseline','migration_optimized')
ORDER BY start_time DESC;
-- DMVs require appropriate permissions; repeat with query-result caching disabled
-- if comparing execution cost. Validate result equality outside this script.
