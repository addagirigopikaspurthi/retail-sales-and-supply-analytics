-- Business analysis queries. Each query starts with "-- name: <key>" so the
-- Python pipeline (src/analysis.py) can load and run them by name.

-- name: kpi_overview
-- Headline KPIs for the whole period.
SELECT
    ROUND(SUM(revenue), 2)                                  AS total_revenue,
    ROUND(SUM(revenue - cogs), 2)                           AS gross_profit,
    ROUND(100.0 * SUM(revenue - cogs) / SUM(revenue), 2)    AS gross_margin_pct,
    SUM(quantity)                                           AS units_sold,
    COUNT(*)                                                AS sales_lines,
    ROUND(SUM(revenue) / SUM(quantity), 2)                  AS avg_selling_price,
    COUNT(DISTINCT sale_date)                               AS trading_days
FROM sales;

-- name: yearly_summary
SELECT
    d.year,
    ROUND(SUM(s.revenue), 2)                                AS revenue,
    ROUND(SUM(s.revenue - s.cogs), 2)                       AS gross_profit,
    SUM(s.quantity)                                         AS units,
    ROUND(100.0 * (SUM(s.revenue) - LAG(SUM(s.revenue)) OVER (ORDER BY d.year))
          / LAG(SUM(s.revenue)) OVER (ORDER BY d.year), 2)  AS revenue_yoy_pct
FROM sales s
JOIN dim_date d ON d.date_key = s.sale_date
GROUP BY d.year
ORDER BY d.year;

-- name: monthly_sales
-- Monthly trend with month-over-month and year-over-year growth (window functions).
WITH m AS (
    SELECT d.year_month, d.year, d.month,
           SUM(s.revenue)              AS revenue,
           SUM(s.revenue - s.cogs)     AS gross_profit,
           SUM(s.quantity)             AS units
    FROM sales s
    JOIN dim_date d ON d.date_key = s.sale_date
    GROUP BY d.year_month, d.year, d.month
)
SELECT year_month, year, month,
       ROUND(revenue, 2)       AS revenue,
       ROUND(gross_profit, 2)  AS gross_profit,
       units,
       ROUND(100.0 * (revenue - LAG(revenue, 1)  OVER w) / LAG(revenue, 1)  OVER w, 2) AS mom_growth_pct,
       ROUND(100.0 * (revenue - LAG(revenue, 12) OVER w) / LAG(revenue, 12) OVER w, 2) AS yoy_growth_pct,
       ROUND(AVG(revenue) OVER (ORDER BY year_month ROWS BETWEEN 2 PRECEDING AND CURRENT ROW), 2)
                                AS revenue_3m_moving_avg
FROM m
WINDOW w AS (ORDER BY year_month)
ORDER BY year_month;

-- name: category_performance
SELECT p.category,
       ROUND(SUM(s.revenue), 2)                                  AS revenue,
       ROUND(SUM(s.revenue - s.cogs), 2)                         AS gross_profit,
       ROUND(100.0 * SUM(s.revenue - s.cogs) / SUM(s.revenue), 2) AS margin_pct,
       SUM(s.quantity)                                           AS units,
       ROUND(100.0 * SUM(s.revenue) / SUM(SUM(s.revenue)) OVER (), 2) AS revenue_share_pct
FROM sales s
JOIN products p ON p.product_id = s.product_id
GROUP BY p.category
ORDER BY revenue DESC;

-- name: store_performance
-- Store league table with rank inside each region.
SELECT st.store_id, st.store_name, st.region, st.city, st.store_format,
       ROUND(SUM(s.revenue), 2)                    AS revenue,
       ROUND(SUM(s.revenue - s.cogs), 2)           AS gross_profit,
       SUM(s.quantity)                             AS units,
       RANK() OVER (ORDER BY SUM(s.revenue) DESC)  AS overall_rank,
       RANK() OVER (PARTITION BY st.region ORDER BY SUM(s.revenue) DESC) AS region_rank
FROM sales s
JOIN stores st ON st.store_id = s.store_id
GROUP BY st.store_id
ORDER BY revenue DESC;

-- name: region_category_matrix
SELECT st.region, p.category, ROUND(SUM(s.revenue), 2) AS revenue
FROM sales s
JOIN stores st   ON st.store_id   = s.store_id
JOIN products p  ON p.product_id  = s.product_id
GROUP BY st.region, p.category
ORDER BY st.region, revenue DESC;

-- name: top_products
SELECT p.sku, p.product_name, p.category,
       ROUND(SUM(s.revenue), 2)          AS revenue,
       SUM(s.quantity)                   AS units,
       ROUND(SUM(s.revenue - s.cogs), 2) AS gross_profit,
       ROUND(100.0 * SUM(s.revenue) / SUM(SUM(s.revenue)) OVER (), 2) AS revenue_share_pct
FROM sales s
JOIN products p ON p.product_id = s.product_id
GROUP BY p.product_id
ORDER BY revenue DESC
LIMIT 15;

-- name: abc_classification
-- Pareto / ABC analysis: A = top 80% of revenue, B = next 15%, C = last 5%.
WITH r AS (
    SELECT p.product_id, p.sku, p.product_name, p.category,
           SUM(s.revenue) AS revenue
    FROM sales s JOIN products p ON p.product_id = s.product_id
    GROUP BY p.product_id
), c AS (
    SELECT *,
           100.0 * SUM(revenue) OVER (ORDER BY revenue DESC
                                      ROWS UNBOUNDED PRECEDING) / SUM(revenue) OVER () AS cum_share
    FROM r
)
SELECT product_id, sku, product_name, category,
       ROUND(revenue, 2)   AS revenue,
       ROUND(cum_share, 2) AS cumulative_share_pct,
       CASE WHEN cum_share <= 80 THEN 'A'
            WHEN cum_share <= 95 THEN 'B'
            ELSE 'C' END    AS abc_class
FROM c
ORDER BY revenue DESC;

-- name: weekday_pattern
SELECT d.day_of_week, d.day_name,
       ROUND(SUM(s.revenue) / COUNT(DISTINCT s.sale_date), 2) AS avg_daily_revenue,
       ROUND(1.0 * SUM(s.quantity) / COUNT(DISTINCT s.sale_date), 1) AS avg_daily_units
FROM sales s
JOIN dim_date d ON d.date_key = s.sale_date
GROUP BY d.day_of_week, d.day_name
ORDER BY d.day_of_week;

-- name: promo_effect
-- Average units per store-product-day on promo vs regular price, by category.
SELECT p.category,
       ROUND(AVG(CASE WHEN s.discount_pct = 0 THEN s.quantity END), 3) AS avg_units_regular,
       ROUND(AVG(CASE WHEN s.discount_pct > 0 THEN s.quantity END), 3) AS avg_units_promo,
       ROUND(100.0 * (AVG(CASE WHEN s.discount_pct > 0 THEN s.quantity END)
                    / AVG(CASE WHEN s.discount_pct = 0 THEN s.quantity END) - 1), 2) AS promo_lift_pct,
       ROUND(SUM(CASE WHEN s.discount_pct > 0 THEN s.revenue ELSE 0 END), 2) AS promo_revenue
FROM sales s
JOIN products p ON p.product_id = s.product_id
GROUP BY p.category
ORDER BY promo_lift_pct DESC;

-- name: inventory_kpis
-- Inventory health by product: turnover, days of supply, stockouts and lost sales.
WITH inv AS (
    SELECT product_id,
           AVG(inv_value)  AS avg_inventory_value,
           AVG(on_hand)    AS avg_on_hand_units,
           SUM(lost)       AS lost_sales_units,
           SUM(so_days)    AS stockout_store_days,
           SUM(sold)       AS units_sold
    FROM (
        SELECT week_end_date, product_id,
               SUM(inventory_value)  AS inv_value,
               SUM(on_hand_units)    AS on_hand,
               SUM(lost_sales_units) AS lost,
               SUM(stockout_days)    AS so_days,
               SUM(units_sold_week)  AS sold
        FROM inventory_weekly
        GROUP BY week_end_date, product_id
    )
    GROUP BY product_id
), cogs AS (
    SELECT product_id, SUM(cogs) AS cogs, COUNT(DISTINCT sale_date) AS days
    FROM sales GROUP BY product_id
)
SELECT p.product_id, p.sku, p.product_name, p.category,
       ROUND(inv.avg_inventory_value, 2)                          AS avg_inventory_value,
       ROUND(c.cogs / inv.avg_inventory_value / 3.0, 2)           AS annual_inventory_turnover,
       ROUND(inv.avg_on_hand_units / (1.0 * inv.units_sold / 1096), 1) AS days_of_supply,
       inv.stockout_store_days,
       inv.lost_sales_units,
       ROUND(100.0 * inv.units_sold / (inv.units_sold + inv.lost_sales_units), 2) AS fill_rate_pct,
       ROUND(inv.lost_sales_units * p.unit_price, 2)              AS est_lost_revenue
FROM inv
JOIN cogs c     ON c.product_id = inv.product_id
JOIN products p ON p.product_id = inv.product_id
ORDER BY est_lost_revenue DESC;

-- name: monthly_stockouts
SELECT substr(week_end_date, 1, 7) AS year_month,
       SUM(stockout_days)           AS stockout_store_product_days,
       SUM(lost_sales_units)        AS lost_sales_units,
       ROUND(100.0 * SUM(units_sold_week) / (SUM(units_sold_week) + SUM(lost_sales_units)), 2) AS fill_rate_pct
FROM inventory_weekly
GROUP BY year_month
ORDER BY year_month;

-- name: supplier_performance
-- Supplier scorecard: on-time delivery, actual vs promised lead time, spend.
SELECT su.supplier_id, su.supplier_name,
       COUNT(*)                                                          AS purchase_orders,
       SUM(po.order_qty)                                                 AS units_ordered,
       ROUND(SUM(po.order_cost), 2)                                      AS spend,
       su.lead_time_days                                                 AS promised_lead_days,
       ROUND(AVG(julianday(po.received_date) - julianday(po.order_date)), 2) AS avg_actual_lead_days,
       ROUND(100.0 * AVG(CASE WHEN po.received_date <= po.promised_date THEN 1.0 ELSE 0 END), 2)
                                                                         AS on_time_pct,
       ROUND(AVG(CASE WHEN po.received_date > po.promised_date
                      THEN julianday(po.received_date) - julianday(po.promised_date) END), 2)
                                                                         AS avg_days_late_when_late
FROM purchase_orders po
JOIN suppliers su ON su.supplier_id = po.supplier_id
WHERE po.received_date IS NOT NULL
GROUP BY su.supplier_id
ORDER BY on_time_pct DESC;

-- name: daily_category_units
-- Feed for the Python forecasting model.
SELECT s.sale_date, p.category, SUM(s.quantity) AS units, ROUND(SUM(s.revenue), 2) AS revenue
FROM sales s
JOIN products p ON p.product_id = s.product_id
GROUP BY s.sale_date, p.category
ORDER BY s.sale_date, p.category;

-- name: monthly_product_units
SELECT d.year_month, s.product_id, SUM(s.quantity) AS units
FROM sales s
JOIN dim_date d ON d.date_key = s.sale_date
GROUP BY d.year_month, s.product_id;

-- name: latest_inventory
SELECT i.store_id, i.product_id, i.on_hand_units, i.on_order_units, i.reorder_point
FROM inventory_weekly i
WHERE i.week_end_date = (SELECT MAX(week_end_date) FROM inventory_weekly);

-- name: monthly_category_demand
-- Unconstrained demand = units sold + units lost to stockouts (from weekly snapshots,
-- attributed to the month of the week-end date). Forecasting on sales alone would
-- learn the stockouts and under-forecast peaks.
WITH sold AS (
    SELECT d.year_month, p.category, SUM(s.quantity) AS units_sold
    FROM sales s
    JOIN dim_date d ON d.date_key = s.sale_date
    JOIN products p ON p.product_id = s.product_id
    GROUP BY d.year_month, p.category
), lost AS (
    SELECT substr(i.week_end_date, 1, 7) AS year_month, p.category,
           SUM(i.lost_sales_units) AS units_lost
    FROM inventory_weekly i
    JOIN products p ON p.product_id = i.product_id
    GROUP BY year_month, p.category
)
SELECT s.year_month, s.category, s.units_sold,
       COALESCE(l.units_lost, 0)                 AS units_lost,
       s.units_sold + COALESCE(l.units_lost, 0)  AS demand_units
FROM sold s
LEFT JOIN lost l ON l.year_month = s.year_month AND l.category = s.category
ORDER BY s.year_month, s.category;

-- name: daily_store_product_recent
-- Last 90 days of daily units per store/product (zero-filled in Python) for safety stock.
SELECT sale_date, store_id, product_id, quantity
FROM sales
WHERE sale_date > date((SELECT MAX(sale_date) FROM sales), '-90 days');
