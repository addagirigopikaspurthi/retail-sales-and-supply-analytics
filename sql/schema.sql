-- Star schema for the retail analytics warehouse (SQLite dialect).
-- Dimensions: stores, products, suppliers, dim_date
-- Facts:      sales (daily store x product), inventory_weekly, purchase_orders

DROP TABLE IF EXISTS sales;
DROP TABLE IF EXISTS inventory_weekly;
DROP TABLE IF EXISTS purchase_orders;
DROP TABLE IF EXISTS products;
DROP TABLE IF EXISTS stores;
DROP TABLE IF EXISTS suppliers;
DROP TABLE IF EXISTS dim_date;

CREATE TABLE stores (
    store_id      INTEGER PRIMARY KEY,
    store_name    TEXT NOT NULL,
    region        TEXT NOT NULL,
    city          TEXT NOT NULL,
    store_format  TEXT NOT NULL,
    size_factor   REAL
);

CREATE TABLE suppliers (
    supplier_id     INTEGER PRIMARY KEY,
    supplier_name   TEXT NOT NULL,
    lead_time_days  INTEGER NOT NULL,
    on_time_rate    REAL
);

CREATE TABLE products (
    product_id    INTEGER PRIMARY KEY,
    sku           TEXT UNIQUE NOT NULL,
    product_name  TEXT NOT NULL,
    category      TEXT NOT NULL,
    supplier_id   INTEGER REFERENCES suppliers(supplier_id),
    unit_price    REAL NOT NULL,
    unit_cost     REAL NOT NULL,
    launch_date   TEXT
);

CREATE TABLE dim_date (
    date_key     TEXT PRIMARY KEY,   -- YYYY-MM-DD
    year         INTEGER,
    quarter      INTEGER,
    month        INTEGER,
    month_name   TEXT,
    year_month   TEXT,               -- YYYY-MM
    week_of_year INTEGER,
    day_of_week  INTEGER,            -- 0 = Monday
    day_name     TEXT,
    is_weekend   INTEGER
);

CREATE TABLE sales (
    sale_id       INTEGER PRIMARY KEY,
    sale_date     TEXT NOT NULL REFERENCES dim_date(date_key),
    store_id      INTEGER NOT NULL REFERENCES stores(store_id),
    product_id    INTEGER NOT NULL REFERENCES products(product_id),
    quantity      INTEGER NOT NULL,
    unit_price    REAL NOT NULL,
    discount_pct  REAL NOT NULL,
    revenue       REAL NOT NULL,
    cogs          REAL NOT NULL
);

CREATE TABLE inventory_weekly (
    week_end_date     TEXT NOT NULL,
    store_id          INTEGER NOT NULL REFERENCES stores(store_id),
    product_id        INTEGER NOT NULL REFERENCES products(product_id),
    on_hand_units     INTEGER,
    on_order_units    INTEGER,
    units_sold_week   INTEGER,
    lost_sales_units  INTEGER,
    stockout_days     INTEGER,
    reorder_point     INTEGER,
    inventory_value   REAL,
    PRIMARY KEY (week_end_date, store_id, product_id)
);

CREATE TABLE purchase_orders (
    po_id          INTEGER PRIMARY KEY,
    order_date     TEXT NOT NULL,
    promised_date  TEXT NOT NULL,
    received_date  TEXT,             -- NULL = still in transit at data cut-off
    store_id       INTEGER REFERENCES stores(store_id),
    product_id     INTEGER REFERENCES products(product_id),
    supplier_id    INTEGER REFERENCES suppliers(supplier_id),
    order_qty      INTEGER,
    order_cost     REAL
);

CREATE INDEX ix_sales_date     ON sales(sale_date);
CREATE INDEX ix_sales_product  ON sales(product_id);
CREATE INDEX ix_sales_store    ON sales(store_id);
CREATE INDEX ix_inv_product    ON inventory_weekly(product_id);
CREATE INDEX ix_po_supplier    ON purchase_orders(supplier_id);
