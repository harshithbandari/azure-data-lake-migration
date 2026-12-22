-- Each issue_count must be 0. Separately compare table counts and fingerprints
-- to the source snapshot, raw and cleaned manifests.
SELECT 'duplicate_customer' AS check_name,COUNT_BIG(*) AS issue_count
FROM (SELECT customer_id FROM dbo.dim_customer GROUP BY customer_id HAVING COUNT_BIG(*)>1) d
UNION ALL SELECT 'duplicate_product',COUNT_BIG(*) FROM
(SELECT product_id FROM dbo.dim_product GROUP BY product_id HAVING COUNT_BIG(*)>1) d
UNION ALL SELECT 'duplicate_order',COUNT_BIG(*) FROM
(SELECT order_id FROM dbo.dim_order GROUP BY order_id HAVING COUNT_BIG(*)>1) d
UNION ALL SELECT 'duplicate_order_line',COUNT_BIG(*) FROM
(SELECT order_id,line_number FROM dbo.fact_order_line GROUP BY order_id,line_number HAVING COUNT_BIG(*)>1) d
UNION ALL SELECT 'orphan_order_customer',COUNT_BIG(*) FROM dbo.dim_order o
LEFT JOIN dbo.dim_customer c ON c.customer_id=o.customer_id WHERE c.customer_id IS NULL
UNION ALL SELECT 'orphan_line_order',COUNT_BIG(*) FROM dbo.fact_order_line f
LEFT JOIN dbo.dim_order o ON o.order_id=f.order_id WHERE o.order_id IS NULL
UNION ALL SELECT 'orphan_line_product',COUNT_BIG(*) FROM dbo.fact_order_line f
LEFT JOIN dbo.dim_product p ON p.product_id=f.product_id WHERE p.product_id IS NULL
UNION ALL SELECT 'invalid_quantity_price',COUNT_BIG(*) FROM dbo.fact_order_line f
WHERE f.quantity<=0 OR f.unit_price_cents<0
UNION ALL SELECT 'invalid_customer_region',COUNT_BIG(*) FROM dbo.dim_customer
WHERE region NOT IN ('NORTH','SOUTH','EAST','WEST')
UNION ALL SELECT 'invalid_order_status',COUNT_BIG(*) FROM dbo.dim_order
WHERE status NOT IN ('COMPLETED','CANCELLED','RETURNED');
