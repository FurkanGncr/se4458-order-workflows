-- Schema for the order processing database (Azure SQL Database).
-- Safe to run more than once: existing tables and indexes are left unchanged.
--
-- Text columns are NVARCHAR because the driver sends NVARCHAR parameters.
-- Comparing those with a VARCHAR key would prevent index seeks.

SET XACT_ABORT ON;

IF OBJECT_ID(N'dbo.customers', N'U') IS NULL
CREATE TABLE dbo.customers (
    customer_id NVARCHAR(50)  NOT NULL CONSTRAINT PK_customers PRIMARY KEY,
    name        NVARCHAR(200) NOT NULL,
    email       NVARCHAR(254) NOT NULL,
    status      NVARCHAR(20)  NOT NULL
        CONSTRAINT CK_customers_status CHECK (status IN (N'ACTIVE', N'BLOCKED'))
);

-- product_id is case sensitive, like the duplicate product check in validate-order.
IF OBJECT_ID(N'dbo.products', N'U') IS NULL
CREATE TABLE dbo.products (
    product_id    NVARCHAR(50) COLLATE Latin1_General_100_BIN2 NOT NULL
        CONSTRAINT PK_products PRIMARY KEY,
    name          NVARCHAR(200) NOT NULL,
    unit_price    DECIMAL(10,2) NOT NULL
        CONSTRAINT CK_products_unit_price CHECK (unit_price >= 0),
    available_qty INT NOT NULL
        CONSTRAINT CK_products_available_qty CHECK (available_qty >= 0),
    updated_at    DATETIME2 NOT NULL
        CONSTRAINT DF_products_updated_at DEFAULT SYSUTCDATETIME()
);

-- customer_id has no foreign key on purpose: an order from an unknown customer
-- must still be recorded as rejected.
IF OBJECT_ID(N'dbo.orders', N'U') IS NULL
CREATE TABLE dbo.orders (
    order_id            NVARCHAR(50)   NOT NULL CONSTRAINT PK_orders PRIMARY KEY,
    customer_id         NVARCHAR(50)   NULL,
    status              NVARCHAR(20)   NOT NULL
        CONSTRAINT CK_orders_status CHECK (status IN
            (N'RECEIVED', N'RESERVED', N'PAID', N'CONFIRMED', N'RELEASED', N'REJECTED')),
    reject_reason       NVARCHAR(50)   NULL,
    subtotal            DECIMAL(10,2)  NULL CONSTRAINT CK_orders_subtotal CHECK (subtotal >= 0),
    discount_amount     DECIMAL(10,2)  NULL CONSTRAINT CK_orders_discount CHECK (discount_amount >= 0),
    delivery_fee        DECIMAL(10,2)  NULL CONSTRAINT CK_orders_delivery_fee CHECK (delivery_fee >= 0),
    total_amount        DECIMAL(10,2)  NULL CONSTRAINT CK_orders_total CHECK (total_amount >= 0),
    payment_method      NVARCHAR(20)   NULL
        CONSTRAINT CK_orders_payment_method CHECK (payment_method IN (N'CREDIT_CARD', N'DEBIT_CARD')),
    payment_token       NVARCHAR(50)   NULL,
    delivery_type       NVARCHAR(20)   NULL
        CONSTRAINT CK_orders_delivery_type CHECK (delivery_type IN (N'STANDARD', N'EXPRESS')),
    notification_status NVARCHAR(20)   NOT NULL
        CONSTRAINT DF_orders_notification_status DEFAULT N'PENDING'
        CONSTRAINT CK_orders_notification_status CHECK (notification_status IN
            (N'PENDING', N'SENT', N'FAILED', N'SKIPPED')),
    source_blob         NVARCHAR(1024) NOT NULL,
    workflow_run_id     NVARCHAR(100)  NOT NULL,
    received_at         DATETIME2      NOT NULL
        CONSTRAINT DF_orders_received_at DEFAULT SYSUTCDATETIME(),
    processed_at        DATETIME2      NULL,
    CONSTRAINT CK_orders_reject_reason CHECK (
        (status = N'REJECTED' AND reject_reason IS NOT NULL)
        OR (status <> N'REJECTED' AND reject_reason IS NULL))
);

IF OBJECT_ID(N'dbo.order_items', N'U') IS NULL
CREATE TABLE dbo.order_items (
    order_id               NVARCHAR(50) NOT NULL
        CONSTRAINT FK_order_items_orders REFERENCES dbo.orders (order_id),
    product_id             NVARCHAR(50) COLLATE Latin1_General_100_BIN2 NOT NULL
        CONSTRAINT FK_order_items_products REFERENCES dbo.products (product_id),
    quantity               INT NOT NULL CONSTRAINT CK_order_items_quantity CHECK (quantity > 0),
    unit_price_at_purchase DECIMAL(10,2) NOT NULL
        CONSTRAINT CK_order_items_unit_price CHECK (unit_price_at_purchase >= 0),
    line_total             DECIMAL(10,2) NOT NULL
        CONSTRAINT CK_order_items_line_total CHECK (line_total >= 0),
    CONSTRAINT PK_order_items PRIMARY KEY (order_id, product_id)
);

IF OBJECT_ID(N'dbo.payments', N'U') IS NULL
CREATE TABLE dbo.payments (
    order_id        NVARCHAR(50)  NOT NULL
        CONSTRAINT PK_payments PRIMARY KEY
        CONSTRAINT FK_payments_orders REFERENCES dbo.orders (order_id),
    status          NVARCHAR(20)  NOT NULL
        CONSTRAINT CK_payments_status CHECK (status IN (N'PENDING', N'SUCCEEDED', N'DECLINED')),
    amount          DECIMAL(10,2) NOT NULL CONSTRAINT CK_payments_amount CHECK (amount >= 0),
    attempt_count   INT           NOT NULL
        CONSTRAINT CK_payments_attempt_count CHECK (attempt_count >= 0),
    transaction_ref NVARCHAR(100) NULL,
    last_error      NVARCHAR(200) NULL,
    updated_at      DATETIME2     NOT NULL
        CONSTRAINT DF_payments_updated_at DEFAULT SYSUTCDATETIME()
);

IF OBJECT_ID(N'dbo.notifications', N'U') IS NULL
CREATE TABLE dbo.notifications (
    notification_id INT IDENTITY(1,1) NOT NULL CONSTRAINT PK_notifications PRIMARY KEY,
    order_id        NVARCHAR(50)  NOT NULL
        CONSTRAINT FK_notifications_orders REFERENCES dbo.orders (order_id),
    customer_id     NVARCHAR(50)  NOT NULL,
    type            NVARCHAR(50)  NOT NULL,
    message         NVARCHAR(500) NOT NULL,
    created_at      DATETIME2     NOT NULL
        CONSTRAINT DF_notifications_created_at DEFAULT SYSUTCDATETIME()
);

-- Used by generate-report.
IF NOT EXISTS (
    SELECT 1 FROM sys.indexes
    WHERE name = N'IX_orders_processed_at_status' AND object_id = OBJECT_ID(N'dbo.orders'))
CREATE INDEX IX_orders_processed_at_status ON dbo.orders (processed_at, status);
