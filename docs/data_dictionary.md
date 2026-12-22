# Data dictionary and quality contract

The generated source represents a small direct-to-consumer retailer. The local source is SQLite, with decimal amounts encoded as decimal strings to emulate lossless export from SQL Server. Azure DDL models corresponding SQL Server types.

| Source | Key | Source field | Canonical representation |
|---|---|---|---|
| customers | customer_id | customer_id | Integer > 0 |
| customers | customer_id | name | Nonempty whitespace-trimmed string |
| customers | customer_id | region | NORTH/SOUTH/EAST/WEST |
| customers | customer_id | created_date | ISO YYYY-MM-DD |
| products | product_id | product_id | Integer > 0 |
| products | product_id | sku | Uppercase, trimmed, unique |
| products | product_id | category | Uppercase trimmed string |
| products | product_id | list_price | list_price_cents: nonnegative integer cents |
| orders | order_id | order_id | Integer > 0 |
| orders | order_id | customer_id | Integer FK to customers |
| orders | order_id | order_date | ISO YYYY-MM-DD |
| orders | order_id | status | COMPLETED, CANCELLED, RETURNED |
| order_lines | order_id + line_number | order_id | Integer FK to orders |
| order_lines | order_id + line_number | line_number | Integer > 0 |
| order_lines | order_id + line_number | product_id | Integer FK to products |
| order_lines | order_id + line_number | quantity | Integer > 0 |
| order_lines | order_id + line_number | unit_price | unit_price_cents: nonnegative integer cents |

Warehouse names are dim_customer, dim_product, dim_order and fact_order_line. Curated fact CSV adds customer_id, order_date, status, region, category, and line_revenue_cents = quantity × unit_price_cents. The partition key is order_month derived from the order date. Currency is synthetic USD; tax, shipping, partial returns, discounts and exchange rates are intentionally outside the scenario.

All public evidence and examples contain only synthetic records. Cloud scripts transfer user-provided source content to their explicitly configured lake/warehouse, so do not use real customer records in a public demo.
