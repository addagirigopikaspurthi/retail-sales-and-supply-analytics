# Retail Sales & Supply Analytics Dashboard

**Python · SQL · Power BI · Excel · Pandas**

A business analytics solution that analyzes sales trends, revenue patterns,
product demand and inventory performance across 8 stores, 48 products and 6
suppliers over three years (2023–2025). It forecasts the next six months of
demand and turns that forecast into a store-level reorder plan.

![Monthly revenue](outputs/charts/01_monthly_revenue.png)

## Pipeline

```
generate_data.py  ──►  data/raw/*.csv            synthetic retail transactions, inventory, POs
load_db.py        ──►  data/processed/retail.db  SQLite star schema (sql/schema.sql)
analysis.py       ──►  sql/analysis.sql          joins, aggregations, window functions
                       + pandas statistics       seasonality index, promo t-test, ABC
                       + Holt-Winters forecast   back-tested against a seasonal-naive baseline
                       + reorder plan            safety stock & reorder points per store × SKU
                  ──►  outputs/Retail_Analytics_Report.xlsx   19 formatted sheets
                  ──►  outputs/charts/*.png
                  ──►  powerbi/data/*.csv        star schema for the Power BI dashboard
build_powerbi.py  ──►  powerbi/RetailSalesSupply.pbip   ready-made Power BI dashboard (4 pages)
```

## Run it

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python run_pipeline.py
```

The whole pipeline takes under 10 seconds. The data is seeded, so every run gives
the same numbers.

## Power BI dashboard

`powerbi/RetailSalesSupply.pbip` is a complete Power BI Project. It contains a star-schema
model with 12 relationships and 33 DAX measures, plus 4 report pages: Sales Overview,
Products & Stores, Demand Forecast, and Inventory & Supply Chain. To use it, put the project at
`C:\RetailAnalytics` and open the `.pbip` in Power BI Desktop (Windows). Click **Refresh**,
then **File → Save as .pbix**. [powerbi/POWER_BI_GUIDE.md](powerbi/POWER_BI_GUIDE.md) has the
details, including how to point it at a different folder.

## Data

The dataset is synthetic but has realistic structure, built in `src/generate_data.py`:

- **Demand drivers:** category seasonality (Toys and Electronics peak in December, Outdoor in June–July), weekday effects, Black Friday, the holiday season and back-to-school, 14 promotions per category per year, store size, and ~5% annual growth.
- **Inventory:** each store × product runs an (s, S) reorder policy sized on *average* demand, with supplier lead times and late deliveries. When stock runs out, the sale is recorded as lost. This is the problem the forecast is meant to fix.

| Table | Rows |
|---|---|
| sales (store × product × day) | 352,612 |
| inventory_weekly | 60,672 |
| purchase_orders | 17,084 |
| products / stores / suppliers | 48 / 8 / 6 |

## SQL analysis (`sql/analysis.sql`)

There are 17 named queries. Each uses joins across the star schema, aggregations and
window functions (`LAG`, `RANK … PARTITION BY`, running `SUM … OVER`, moving averages):

KPI overview · yearly & monthly trend with MoM/YoY growth · category and store
performance · region × category matrix · top products · ABC (Pareto)
classification · weekday pattern · promotion lift · inventory KPIs (turnover,
days of supply, fill rate, lost revenue) · monthly stockouts · supplier
scorecard · unconstrained demand (units sold + units lost).

## Key results

| Metric | Value |
|---|---|
| Revenue (3 yrs) | **$73.3M**, growing 5.1% (2024) and 4.9% (2025) YoY |
| Gross margin | 35.4% (Apparel 49.9% to Grocery 21.8%) |
| Top category | Electronics: 27.5% of revenue, but the lowest margin after Grocery |
| Pareto | 27 of 48 SKUs (56%) make up 80% of revenue |
| Peak day | Saturday sells ~60% more than Monday |
| Promotions | +21% to +70% unit lift by category, all significant (Welch t-test, p < 0.001) |
| Fill rate | 95.9% overall, but it **drops to ~85% every December** |
| Lost sales | ~$4.8M of estimated lost revenue, mostly Outdoor in summer and Electronics/Toys in Q4 |
| Supplier on-time | 96% (FreshFarm) down to 79% (TrailMark Outdoor) |

![Seasonality](outputs/charts/03_seasonality_heatmap.png)

## Demand forecasting

The model forecasts **unconstrained demand** (units sold + units lost to stockouts),
not sales. Forecasting sales alone would teach the model the stockouts and
under-forecast every peak.

The model is Holt-Winters exponential smoothing (additive trend, multiplicative
seasonality), written in NumPy. Its smoothing parameters are grid-searched per
category. To test it, the model was trained through June 2025 and scored on
July–December 2025:

| Model | WAPE | MAPE | Bias |
|---|---|---|---|
| **Holt-Winters** | **9.1%** | **9.2%** | **-0.4%** |
| Seasonal naive (same month last year) | 9.7% | 10.1% | -7.0% |

Holt-Winters is slightly more accurate. Its main gain is that it is almost
unbiased: the naive baseline under-forecasts by 7%, which would repeat the
holiday stockouts. The final model is refit on all 36 months and forecasts
January–June 2026 with 80% intervals.

![Forecast](outputs/charts/04_demand_forecast.png)

## Replenishment plan

For January 2026, each category forecast is split to store × SKU by recent
sales mix. The plan then computes:

- safety stock = 1.65 × σ(daily demand) × √(lead time + 1 day buffer), for a ~95% service level
- reorder point = forecast daily demand × lead time + safety stock
- order-up-to = reorder point + 14 days of cover

Result: 70 store-SKUs are stocked out and need expediting, 36 should be reordered
now, 14 are overstocked (more than 60 days of cover) and 264 are healthy.

## Project structure

```
├── run_pipeline.py
├── requirements.txt
├── src/
│   ├── generate_data.py      synthetic data + inventory simulation
│   ├── load_db.py            CSV → SQLite, data-quality checks, date dimension
│   ├── analysis.py           SQL runner, statistics, forecasting, reorder plan, exports
│   └── build_powerbi.py      generates the Power BI project (TMDL model + PBIR report)
├── sql/
│   ├── schema.sql            star schema
│   └── analysis.sql          17 analysis queries
├── outputs/
│   ├── Retail_Analytics_Report.xlsx
│   └── charts/
└── powerbi/
    ├── RetailSalesSupply.pbip            open this in Power BI Desktop
    ├── RetailSalesSupply.SemanticModel/  tables, relationships, DAX measures (TMDL)
    ├── RetailSalesSupply.Report/         4 pages, 36 visuals (PBIR)
    ├── POWER_BI_GUIDE.md                 how to open it; model & DAX reference
    └── data/                             star-schema CSVs the model loads
```

## Resume bullets (with this project's numbers)

- Developed a business analytics solution analyzing **$73M in sales across 350K+ retail transactions** (8 stores, 48 SKUs, 3 years) to surface sales trends, revenue patterns, product demand and inventory performance.
- Applied SQL joins, aggregations and window functions, plus Python (Pandas/NumPy) statistical analysis and modelling, to quantify seasonality, promo lift and ABC classes. Built a Holt-Winters demand forecast with **9.1% WAPE** and near-zero bias (vs. -7% for a seasonal-naive baseline).
- Developed interactive Power BI dashboards tracking sales, revenue, demand forecasts, inventory levels and supply-chain KPIs (fill rate, turnover, supplier on-time %). They surfaced **~$4.8M in stockout-driven lost revenue** and drove a forecast-based reorder plan.
