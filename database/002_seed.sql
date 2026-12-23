-- Seed customers and products. Safe to run more than once: existing rows are
-- left unchanged. Use reset_demo.sql to restore stock and prices.

SET XACT_ABORT ON;

INSERT INTO dbo.customers (customer_id, name, email, status)
SELECT s.customer_id, s.name, s.email, s.status
FROM (VALUES
    (N'CUST-101', N'Ayşe Yılmaz',  N'ayse.yilmaz@example.com',  N'ACTIVE'),
    (N'CUST-102', N'Mehmet Demir', N'mehmet.demir@example.com', N'ACTIVE'),
    (N'CUST-103', N'Zeynep Kaya',  N'zeynep.kaya@example.com',  N'BLOCKED'),
    (N'CUST-104', N'Can Öztürk',   N'can.ozturk@example.com',   N'ACTIVE'),
    -- Test only: notifications to @fail.example always fail.
    (N'CUST-105', N'Elif Şahin',   N'elif.sahin@fail.example',  N'ACTIVE')
) AS s (customer_id, name, email, status)
WHERE NOT EXISTS (SELECT 1 FROM dbo.customers AS c WHERE c.customer_id = s.customer_id);

INSERT INTO dbo.products (product_id, name, unit_price, available_qty)
SELECT s.product_id, s.name, s.unit_price, s.available_qty
FROM (VALUES
    (N'P100', N'Wireless Mouse',           25.00, 100),
    (N'P200', N'Mechanical Keyboard',      80.00,  50),
    (N'P300', N'27" Monitor',             320.00,  20),
    (N'P500', N'USB-C Hub',                40.00,   2),
    (N'P600', N'Limited Edition Headset', 150.00,   1)
) AS s (product_id, name, unit_price, available_qty)
WHERE NOT EXISTS (
    SELECT 1 FROM dbo.products AS p
    WHERE p.product_id = s.product_id COLLATE Latin1_General_100_BIN2);
