-- SQL Server source schema and sample data. Run in a disposable database, once.
-- Not executed in the local SQLite demonstration.
CREATE TABLE dbo.customers (
    customer_id int NOT NULL PRIMARY KEY,
    name nvarchar(100) NOT NULL,
    region nvarchar(20) NOT NULL,
    created_date date NOT NULL
);
CREATE TABLE dbo.products (
    product_id int NOT NULL PRIMARY KEY,
    sku nvarchar(20) NOT NULL,
    category nvarchar(40) NOT NULL,
    list_price decimal(13,2) NOT NULL
);
CREATE TABLE dbo.orders (
    order_id bigint NOT NULL PRIMARY KEY,
    customer_id int NOT NULL REFERENCES dbo.customers(customer_id),
    order_date date NOT NULL,
    status nvarchar(20) NOT NULL
);
CREATE TABLE dbo.order_lines (
    order_id bigint NOT NULL REFERENCES dbo.orders(order_id),
    line_number int NOT NULL,
    product_id int NOT NULL REFERENCES dbo.products(product_id),
    quantity int NOT NULL,
    unit_price decimal(13,2) NOT NULL,
    PRIMARY KEY(order_id,line_number)
);
INSERT dbo.customers VALUES (1,' Customer One ',' north ','20220101'),(2,'Customer Two','east','20220102');
INSERT dbo.products VALUES(101,'sku-a',' home ',19.95),(102,'sku-b','GROCERY',4.99);
INSERT dbo.orders VALUES(10001,1,'20250601','completed'),(10002,2,'20250602','returned');
INSERT dbo.order_lines VALUES(10001,1,101,2,18.95),(10001,2,102,1,4.89),(10002,1,101,1,19.95);
