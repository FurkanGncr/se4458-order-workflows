-- *** DEMO ONLY. NEVER RUN THIS AGAINST REAL DATA. ***
-- Deletes ALL orders, payments and notifications, and restores the stock and
-- prices of the seeded products to the values in 002_seed.sql.

SET XACT_ABORT ON;

BEGIN TRANSACTION;

DELETE FROM dbo.notifications;
DELETE FROM dbo.payments;
DELETE FROM dbo.order_items;
DELETE FROM dbo.orders;

UPDATE p
SET p.unit_price = s.unit_price,
    p.available_qty = s.available_qty,
    p.updated_at = SYSUTCDATETIME()
FROM dbo.products AS p
JOIN (VALUES
    (N'P100',  25.00, 100),
    (N'P200',  80.00,  50),
    (N'P300', 320.00,  20),
    (N'P500',  40.00,   2),
    (N'P600', 150.00,   1)
) AS s (product_id, unit_price, available_qty)
    ON p.product_id = s.product_id COLLATE Latin1_General_100_BIN2;

COMMIT TRANSACTION;
