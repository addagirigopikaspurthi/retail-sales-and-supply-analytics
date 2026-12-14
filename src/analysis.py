"""
Retail sales & supply analytics: runs the SQL layer, adds Python statistics,
forecasts demand, builds a reorder plan, and exports results for Excel / Power BI.

Outputs
  outputs/Retail_Analytics_Report.xlsx   formatted multi-sheet workbook
  outputs/charts/*.png                   static charts
  powerbi/data/*.csv                     star-schema tables for Power BI
"""
import math
import re
import sqlite3
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.dates as mdates  # noqa: E402
import matplotlib.ticker as mtick  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "processed" / "retail.db"
OUT = ROOT / "outputs"
CHARTS = OUT / "charts"
PBI = ROOT / "powerbi" / "data"

FORECAST_HORIZON = 6      # months ahead
BACKTEST_MONTHS = 6       # hold-out for accuracy check
SERVICE_LEVEL_Z = 1.65    # ~95% cycle service level
REVIEW_DAYS = 14          # cover period added on top of the reorder point

# Fixed categorical order -> colour follows the category everywhere.
CATEGORIES = ["Electronics", "Apparel", "Outdoor", "Home & Kitchen", "Grocery", "Toys"]
PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
CAT_COLOR = dict(zip(CATEGORIES, PALETTE))
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"


# --------------------------------------------------------------------------- #
# SQL helpers
# --------------------------------------------------------------------------- #
def load_queries() -> dict:
    text = (ROOT / "sql" / "analysis.sql").read_text()
    parts = re.split(r"^-- name: (\w+)\s*$", text, flags=re.M)
    return {k: v.strip() for k, v in zip(parts[1::2], parts[2::2])}


def run_sql(con, queries) -> dict:
    return {k: pd.read_sql(q, con) for k, q in queries.items()}


# --------------------------------------------------------------------------- #
# Statistics
# --------------------------------------------------------------------------- #
def seasonality_index(demand: pd.DataFrame) -> pd.DataFrame:
    """Monthly seasonal index per category (1.00 = average month), de-trended by year."""
    df = demand.copy()
    df["year"] = df.year_month.str[:4].astype(int)
    df["month"] = df.year_month.str[5:7].astype(int)
    df["yearly_mean"] = df.groupby(["category", "year"]).demand_units.transform("mean")
    df["ratio"] = df.demand_units / df.yearly_mean
    idx = df.pivot_table(index="category", columns="month", values="ratio", aggfunc="mean")
    idx.columns = [pd.Timestamp(2000, m, 1).strftime("%b") for m in idx.columns]
    idx = idx.reindex(CATEGORIES).round(3)
    idx["peak_month"] = idx.idxmax(axis=1)
    idx["peak_to_trough"] = (idx.iloc[:, :12].max(axis=1) / idx.iloc[:, :12].min(axis=1)).round(2)
    return idx.reset_index()


def promo_ttest(con) -> pd.DataFrame:
    """Welch t-test: are promo-day units significantly higher than regular-day units?"""
    df = pd.read_sql(
        "SELECT p.category, s.quantity, s.discount_pct FROM sales s "
        "JOIN products p ON p.product_id = s.product_id", con)
    rows = []
    for cat in CATEGORIES:
        g = df[df.category == cat]
        a, b = g.loc[g.discount_pct > 0, "quantity"], g.loc[g.discount_pct == 0, "quantity"]
        se = math.sqrt(a.var() / len(a) + b.var() / len(b))
        t = (a.mean() - b.mean()) / se
        p = math.erfc(abs(t) / math.sqrt(2))  # two-sided, normal approx (n is large)
        r = np.corrcoef(g.discount_pct, g.quantity)[0, 1]
        rows.append(dict(category=cat, n_promo=len(a), n_regular=len(b),
                         mean_units_promo=round(a.mean(), 3), mean_units_regular=round(b.mean(), 3),
                         t_stat=round(t, 2), p_value=float(f"{p:.3g}"),
                         significant_5pct=p < 0.05, corr_discount_units=round(r, 3)))
    return pd.DataFrame(rows)


# --------------------------------------------------------------------------- #
# Forecasting: Holt-Winters (additive trend, multiplicative seasonality)
# --------------------------------------------------------------------------- #
def _hw(y, m, a, b, g, h):
    n = len(y)
    k = n // m
    level = y[:m].mean()
    trend = (y[m:2 * m].mean() - y[:m].mean()) / m
    season = np.mean([y[i * m:(i + 1) * m] / y[i * m:(i + 1) * m].mean() for i in range(k)], axis=0)
    season = season / season.mean()
    fitted = np.empty(n)
    for t in range(n):
        s = season[t % m]
        fitted[t] = (level + trend) * s
        new_level = a * y[t] / s + (1 - a) * (level + trend)
        trend = b * (new_level - level) + (1 - b) * trend
        season[t % m] = g * y[t] / new_level + (1 - g) * s
        level = new_level
    fc = np.array([(level + i * trend) * season[(n + i - 1) % m] for i in range(1, h + 1)])
    return fitted, fc


def holt_winters(y, m=12, h=6):
    """Grid-search smoothing parameters on one-step-ahead SSE (after the first season)."""
    y = np.asarray(y, float)
    best = None
    for a in np.arange(0.05, 0.95, 0.05):
        for b in (0.0, 0.01, 0.03, 0.05, 0.1, 0.2):
            for g in np.arange(0.0, 0.85, 0.1):
                fit, fc = _hw(y, m, a, b, g, h)
                sse = np.sum((y[m:] - fit[m:]) ** 2)
                if best is None or sse < best[0]:
                    best = (sse, a, b, g, fit, fc)
    sse, a, b, g, fit, fc = best
    rmse = math.sqrt(sse / (len(y) - m))
    return dict(alpha=round(a, 2), beta=b, gamma=round(g, 2), fitted=fit, forecast=fc, rmse=rmse)


def accuracy(actual, pred):
    actual, pred = np.asarray(actual, float), np.asarray(pred, float)
    return dict(
        MAPE_pct=round(100 * np.mean(np.abs(actual - pred) / actual), 2),
        WAPE_pct=round(100 * np.abs(actual - pred).sum() / actual.sum(), 2),
        bias_pct=round(100 * (pred.sum() - actual.sum()) / actual.sum(), 2),
    )


def forecast_demand(demand: pd.DataFrame):
    piv = demand.pivot(index="year_month", columns="category", values="demand_units")[CATEGORIES]
    months = list(piv.index)
    future = pd.period_range(pd.Period(months[-1], "M") + 1, periods=FORECAST_HORIZON, freq="M")
    future = [str(p) for p in future]

    backtest, rows, params = [], [], []
    for cat in CATEGORIES:
        y = piv[cat].values.astype(float)
        # 1) back-test: train on all but the last BACKTEST_MONTHS
        train, test = y[:-BACKTEST_MONTHS], y[-BACKTEST_MONTHS:]
        hw_bt = holt_winters(train, h=BACKTEST_MONTHS)
        naive = y[-BACKTEST_MONTHS - 12:-12]          # same month last year
        for model, pred in (("Holt-Winters", hw_bt["forecast"]), ("Seasonal naive", naive)):
            backtest.append(dict(category=cat, model=model, **accuracy(test, pred)))
        # 2) final model on full history
        hw = holt_winters(y, h=FORECAST_HORIZON)
        params.append(dict(category=cat, alpha=hw["alpha"], beta=hw["beta"], gamma=hw["gamma"],
                           insample_rmse=round(hw["rmse"], 1)))
        for i, ym in enumerate(months):
            rows.append(dict(year_month=ym, category=cat, actual_demand=y[i],
                             fitted=round(hw["fitted"][i], 1) if i >= 12 else np.nan,
                             backtest_forecast=(round(hw_bt["forecast"][i - len(train)], 1)
                                                if i >= len(train) else np.nan),
                             forecast=np.nan, lower_80=np.nan, upper_80=np.nan, type="Actual"))
        for i, ym in enumerate(future):
            band = 1.28 * hw["rmse"] * math.sqrt(i + 1)
            f = hw["forecast"][i]
            rows.append(dict(year_month=ym, category=cat, actual_demand=np.nan, fitted=np.nan,
                             backtest_forecast=np.nan, forecast=round(f, 1),
                             lower_80=round(max(f - band, 0), 1), upper_80=round(f + band, 1),
                             type="Forecast"))
    bt = pd.DataFrame(backtest)
    summary = bt.groupby("model")[["MAPE_pct", "WAPE_pct", "bias_pct"]].mean().round(2).reset_index()
    summary.insert(0, "category", "ALL (mean)")
    bt = pd.concat([bt, summary], ignore_index=True)
    return pd.DataFrame(rows), bt, pd.DataFrame(params), future


# --------------------------------------------------------------------------- #
# Replenishment plan
# --------------------------------------------------------------------------- #
def reorder_plan(r, fc, products, stores, suppliers, future):
    """Store x product reorder points for the first forecast month."""
    first = future[0]
    days_in_month = pd.Period(first, "M").days_in_month
    cat_fc = fc[(fc.type == "Forecast") & (fc.year_month == first)].set_index("category").forecast

    # split category forecast to store x product by share of last-12-month sales
    mpu = r["monthly_product_units"]
    last12 = sorted(mpu.year_month.unique())[-12:]
    recent = pd.read_sql(
        "SELECT store_id, product_id, SUM(quantity) AS units FROM sales "
        f"WHERE substr(sale_date,1,7) >= '{last12[0]}' GROUP BY store_id, product_id",
        sqlite3.connect(DB))
    recent = recent.merge(products[["product_id", "category"]], on="product_id")
    recent["share"] = recent.units / recent.groupby("category").units.transform("sum")
    recent["fc_month_units"] = recent.share * recent.category.map(cat_fc)
    recent["fc_daily_units"] = recent.fc_month_units / days_in_month

    # daily demand volatility (zero-filled) over last 90 days
    d = r["daily_store_product_recent"]
    days = pd.date_range(pd.to_datetime(d.sale_date).min(), pd.to_datetime(d.sale_date).max())
    full = (d.assign(sale_date=pd.to_datetime(d.sale_date))
              .pivot_table(index="sale_date", columns=["store_id", "product_id"],
                           values="quantity", aggfunc="sum")
              .reindex(days).fillna(0))
    sd = full.std().rename("daily_std").reset_index()

    plan = (recent.merge(sd, on=["store_id", "product_id"], how="left")
                  .merge(products[["product_id", "sku", "product_name", "supplier_id", "unit_cost"]],
                         on="product_id")
                  .merge(suppliers[["supplier_id", "supplier_name", "lead_time_days"]], on="supplier_id")
                  .merge(stores[["store_id", "store_name"]], on="store_id")
                  .merge(r["latest_inventory"], on=["store_id", "product_id"]))
    plan["daily_std"] = plan.daily_std.fillna(0)
    # buffer the lead time by 1 day for observed supplier lateness
    L = plan.lead_time_days + 1
    plan["safety_stock"] = np.ceil(SERVICE_LEVEL_Z * plan.daily_std * np.sqrt(L))
    plan["recommended_reorder_point"] = np.ceil(plan.fc_daily_units * L + plan.safety_stock)
    plan["order_up_to"] = plan.recommended_reorder_point + np.ceil(plan.fc_daily_units * REVIEW_DAYS)
    position = plan.on_hand_units + plan.on_order_units
    plan["suggested_order_qty"] = np.where(position <= plan.recommended_reorder_point,
                                           plan.order_up_to - position, 0).astype(int)
    plan["suggested_order_cost"] = (plan.suggested_order_qty * plan.unit_cost).round(2)
    plan["days_of_cover"] = (position / plan.fc_daily_units.replace(0, np.nan)).round(1)
    plan["status"] = np.select(
        [plan.on_hand_units <= 0, position <= plan.recommended_reorder_point,
         plan.days_of_cover > 60],
        ["Stocked out - expedite", "Reorder now", "Overstock"], "Healthy")
    plan["forecast_month"] = first
    cols = ["forecast_month", "store_id", "store_name", "product_id", "sku", "product_name",
            "category", "supplier_name", "lead_time_days", "fc_month_units", "fc_daily_units",
            "daily_std", "on_hand_units", "on_order_units", "reorder_point",
            "recommended_reorder_point", "safety_stock", "order_up_to", "suggested_order_qty",
            "suggested_order_cost", "days_of_cover", "status"]
    plan = plan[cols].rename(columns={"reorder_point": "current_reorder_point"})
    for c in ["fc_month_units", "fc_daily_units", "daily_std"]:
        plan[c] = plan[c].round(2)
    priority = {"Stocked out - expedite": 0, "Reorder now": 1, "Overstock": 2, "Healthy": 3}
    return (plan.assign(_p=plan.status.map(priority))
                .sort_values(["_p", "suggested_order_cost"], ascending=[True, False])
                .drop(columns="_p"))


# --------------------------------------------------------------------------- #
# Charts
# --------------------------------------------------------------------------- #
def _style(ax, title, subtitle=None):
    ax.set_title(title, loc="left", fontsize=13, color=INK, fontweight="bold", pad=22 if subtitle else 10)
    if subtitle:
        ax.text(0, 1.02, subtitle, transform=ax.transAxes, fontsize=9.5, color=INK2)
    for s in ("top", "right", "left"):
        ax.spines[s].set_visible(False)
    ax.spines["bottom"].set_color("#bbbbbb")
    ax.tick_params(colors=INK2, labelsize=9, length=0)
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)


def money(x, _=None):
    return f"${x/1e6:.2f}M" if abs(x) >= 1e6 else f"${x/1e3:.0f}K"


def make_charts(r, fc, seas):
    CHARTS.mkdir(parents=True, exist_ok=True)
    plt.rcParams.update({"font.family": "sans-serif", "figure.dpi": 130})

    # 1. monthly revenue + 3-month moving average
    ms = r["monthly_sales"]
    x = pd.to_datetime(ms.year_month)
    fig, ax = plt.subplots(figsize=(10, 4.2))
    ax.plot(x, ms.revenue, color=PALETTE[0], lw=2, marker="o", ms=4, label="Monthly revenue")
    ax.plot(x, ms.revenue_3m_moving_avg, color=INK2, lw=1.5, ls="--", label="3-month moving avg")
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(money))
    _style(ax, "Monthly revenue, 2023-2025", "December peaks every year; revenue grows ~4-5% YoY")
    ax.legend(frameon=False, fontsize=9, loc="upper left")
    fig.tight_layout(); fig.savefig(CHARTS / "01_monthly_revenue.png"); plt.close(fig)

    # 2. category revenue & margin
    cp = r["category_performance"].set_index("category").reindex(CATEGORIES)
    order = cp.sort_values("revenue").index
    fig, ax = plt.subplots(figsize=(9, 4))
    bars = ax.barh(order, cp.loc[order, "revenue"], color=[CAT_COLOR[c] for c in order], height=0.6)
    for b_, c in zip(bars, order):
        ax.text(b_.get_width(), b_.get_y() + b_.get_height() / 2,
                f"  {money(b_.get_width())} · {cp.loc[c, 'margin_pct']:.0f}% margin",
                va="center", fontsize=9, color=INK)
    ax.xaxis.set_major_formatter(mtick.FuncFormatter(money))
    _style(ax, "Revenue by category", "Label shows revenue and gross margin")
    ax.grid(axis="y", visible=False); ax.grid(axis="x", color=GRID)
    ax.set_xlim(0, cp.revenue.max() * 1.35)
    fig.tight_layout(); fig.savefig(CHARTS / "02_category_revenue.png"); plt.close(fig)

    # 3. seasonality heatmap (sequential, one hue)
    months = seas.columns[1:13]
    data = seas.set_index("category")[months].values.astype(float)
    fig, ax = plt.subplots(figsize=(10, 3.8))
    im = ax.imshow(data, cmap="Blues", aspect="auto", vmin=0.3, vmax=max(2.2, data.max()))
    ax.set_xticks(range(12)); ax.set_xticklabels(months)
    ax.set_yticks(range(len(CATEGORIES))); ax.set_yticklabels(seas.category)
    for i in range(data.shape[0]):
        for j in range(12):
            ax.text(j, i, f"{data[i, j]:.2f}", ha="center", va="center", fontsize=8,
                    color="white" if data[i, j] > 1.4 else INK)
    _style(ax, "Seasonal demand index by category", "1.00 = average month; Toys & Electronics peak in Dec, Outdoor in Jun-Jul")
    ax.grid(False)
    fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01).outline.set_visible(False)
    fig.tight_layout(); fig.savefig(CHARTS / "03_seasonality_heatmap.png"); plt.close(fig)

    # 4. forecast small multiples
    fig, axes = plt.subplots(2, 3, figsize=(13, 6.5), sharex=True)
    for ax, cat in zip(axes.flat, CATEGORIES):
        g = fc[fc.category == cat]
        act, fut = g[g.type == "Actual"], g[g.type == "Forecast"]
        xa, xf = pd.to_datetime(act.year_month), pd.to_datetime(fut.year_month)
        ax.plot(xa, act.actual_demand, color=CAT_COLOR[cat], lw=2, label="Actual demand")
        ax.plot(xa, act.backtest_forecast, color=INK, lw=1.3, ls=":", label="Back-test forecast")
        ax.plot(xf, fut.forecast, color=CAT_COLOR[cat], lw=2, ls="--", label="Forecast")
        ax.fill_between(xf, fut.lower_80, fut.upper_80, color=CAT_COLOR[cat], alpha=0.15, lw=0,
                        label="80% interval")
        _style(ax, cat)
        ax.yaxis.set_major_formatter(mtick.FuncFormatter(lambda v, _: f"{v/1e3:.0f}K"))
        ax.xaxis.set_major_locator(mdates.YearLocator())
        ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y"))
    axes.flat[0].legend(frameon=False, fontsize=8, loc="upper left")
    fig.suptitle("Monthly demand (units): history, 6-month back-test and 6-month forecast",
                 x=0.01, ha="left", fontsize=13, fontweight="bold", color=INK)
    fig.tight_layout(); fig.savefig(CHARTS / "04_demand_forecast.png"); plt.close(fig)

    # 5. fill rate & stockouts
    so = r["monthly_stockouts"]
    fig, ax = plt.subplots(figsize=(10, 3.8))
    ax.plot(pd.to_datetime(so.year_month), so.fill_rate_pct, color=PALETTE[0], lw=2, marker="o", ms=4)
    ax.axhline(95, color=INK2, lw=1, ls="--"); ax.text(pd.to_datetime(so.year_month).iloc[0], 95.3,
                                                       "95% target", fontsize=8.5, color=INK2)
    ax.yaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
    _style(ax, "Fill rate (units sold / demand) by month",
           "Static reorder points can't keep up with seasonal peaks: fill rate collapses every December")
    fig.tight_layout(); fig.savefig(CHARTS / "05_fill_rate.png"); plt.close(fig)

    # 6. supplier scorecard
    sp = r["supplier_performance"].sort_values("on_time_pct")
    fig, ax = plt.subplots(figsize=(9, 3.8))
    ax.barh(sp.supplier_name, sp.on_time_pct, color=PALETTE[0], height=0.6)
    for y_, (v, lt, pl) in enumerate(zip(sp.on_time_pct, sp.avg_actual_lead_days, sp.promised_lead_days)):
        ax.text(v, y_, f"  {v:.0f}% on time · {lt:.1f}d actual vs {pl}d promised",
                va="center", fontsize=9, color=INK)
    ax.set_xlim(0, 150); ax.xaxis.set_major_formatter(mtick.PercentFormatter(decimals=0))
    ax.set_xticks([0, 25, 50, 75, 100])
    _style(ax, "Supplier on-time delivery")
    ax.grid(axis="y", visible=False); ax.grid(axis="x", color=GRID)
    fig.tight_layout(); fig.savefig(CHARTS / "06_supplier_on_time.png"); plt.close(fig)


# --------------------------------------------------------------------------- #
# Excel report
# --------------------------------------------------------------------------- #
def write_excel(sheets: dict, path: Path):
    from openpyxl.chart import LineChart, Reference
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    with pd.ExcelWriter(path, engine="openpyxl") as xw:
        for name, df in sheets.items():
            df.to_excel(xw, sheet_name=name, index=False)
        wb = xw.book
        head_fill = PatternFill("solid", fgColor="1F3864")
        for name, df in sheets.items():
            ws = wb[name]
            ws.freeze_panes = "A2"
            for cell in ws[1]:
                cell.font = Font(bold=True, color="FFFFFF")
                cell.fill = head_fill
                cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
            ws.row_dimensions[1].height = 32
            for i, col in enumerate(df.columns, start=1):
                width = max(len(str(col)), *(len(str(v)) for v in df[col].head(200))) + 2
                ws.column_dimensions[get_column_letter(i)].width = min(max(width, 9), 40)
                lc = col.lower()
                fmt = None
                if any(k in lc for k in ("revenue", "profit", "cost", "spend", "value")) and "pct" not in lc:
                    fmt = '"$"#,##0'
                elif lc.endswith("pct") or lc.endswith("_pct"):
                    fmt = '0.00"%"'
                elif lc in ("units", "units_sold", "demand_units", "quantity") or lc.endswith("_units"):
                    fmt = "#,##0"
                if fmt:
                    for row in ws.iter_rows(min_row=2, min_col=i, max_col=i):
                        row[0].number_format = fmt
            ws.auto_filter.ref = ws.dimensions

        # native Excel chart on the monthly trend sheet
        ws = wb["Monthly Trend"]
        n = len(sheets["Monthly Trend"])
        ch = LineChart()
        ch.title, ch.height, ch.width = "Monthly revenue", 8, 22
        ch.y_axis.title, ch.y_axis.numFmt = "Revenue", '"$"#,##0'
        ch.add_data(Reference(ws, min_col=4, min_row=1, max_row=n + 1), titles_from_data=True)
        ch.add_data(Reference(ws, min_col=9, min_row=1, max_row=n + 1), titles_from_data=True)
        ch.set_categories(Reference(ws, min_col=1, min_row=2, max_row=n + 1))
        ws.add_chart(ch, "K2")


# --------------------------------------------------------------------------- #
# Power BI export (star schema)
# --------------------------------------------------------------------------- #
def export_powerbi(con, fc, plan, abc):
    PBI.mkdir(parents=True, exist_ok=True)
    q = lambda s: pd.read_sql(s, con)  # noqa: E731
    dim_product = q("SELECT * FROM products").merge(abc[["product_id", "abc_class"]], on="product_id")
    tables = {
        "dim_date": q("SELECT * FROM dim_date"),
        "dim_product": dim_product,
        "dim_store": q("SELECT * FROM stores"),
        "dim_supplier": q("SELECT * FROM suppliers"),
        "fact_sales": q("SELECT * FROM sales"),
        "fact_inventory_weekly": q("SELECT * FROM inventory_weekly"),
        "fact_purchase_orders": q("SELECT * FROM purchase_orders"),
        "fact_demand_forecast": fc.assign(month_start=fc.year_month + "-01"),
        "reorder_plan": plan,
    }
    for name, df in tables.items():
        df.to_csv(PBI / f"{name}.csv", index=False)
    return {k: len(v) for k, v in tables.items()}


# --------------------------------------------------------------------------- #
def main():
    OUT.mkdir(exist_ok=True)
    con = sqlite3.connect(DB)
    r = run_sql(con, load_queries())
    products = pd.read_sql("SELECT * FROM products", con)
    stores = pd.read_sql("SELECT * FROM stores", con)
    suppliers = pd.read_sql("SELECT * FROM suppliers", con)

    seas = seasonality_index(r["monthly_category_demand"])
    ttest = promo_ttest(con)
    fc, backtest, params, future = forecast_demand(r["monthly_category_demand"])
    plan = reorder_plan(r, fc, products, stores, suppliers, future)
    make_charts(r, fc, seas)

    kpi = r["kpi_overview"].T.reset_index()
    kpi.columns = ["metric", "value"]
    inv = r["inventory_kpis"]
    extra = pd.DataFrame([
        ("overall_fill_rate_pct", round(100 - 100 * inv.lost_sales_units.sum()
                                        / (r["kpi_overview"].units_sold[0] + inv.lost_sales_units.sum()), 2)),
        ("est_lost_revenue", round(inv.est_lost_revenue.sum(), 2)),
        ("avg_inventory_turnover", round(inv.annual_inventory_turnover.mean(), 2)),
        ("forecast_wape_pct_holt_winters", backtest.query("category=='ALL (mean)' and model=='Holt-Winters'").WAPE_pct.iloc[0]),
        ("forecast_wape_pct_seasonal_naive", backtest.query("category=='ALL (mean)' and model=='Seasonal naive'").WAPE_pct.iloc[0]),
        ("skus_to_reorder_now", int((plan.suggested_order_qty > 0).sum())),
        ("suggested_po_value", round(plan.suggested_order_cost.sum(), 2)),
    ], columns=["metric", "value"])
    kpi = pd.concat([kpi, extra], ignore_index=True)

    fc_wide = (fc[fc.type == "Forecast"]
               .pivot(index="year_month", columns="category", values="forecast")[CATEGORIES]
               .round(0).reset_index())

    sheets = {
        "KPI Summary": kpi,
        "Yearly": r["yearly_summary"],
        "Monthly Trend": r["monthly_sales"],
        "Category": r["category_performance"],
        "Stores": r["store_performance"],
        "Region x Category": r["region_category_matrix"].pivot(index="region", columns="category",
                                                               values="revenue").reset_index(),
        "Top Products": r["top_products"],
        "ABC Analysis": r["abc_classification"],
        "Weekday": r["weekday_pattern"],
        "Promo Effect": r["promo_effect"].merge(ttest[["category", "t_stat", "p_value", "corr_discount_units"]],
                                                on="category"),
        "Seasonality Index": seas,
        "Demand Forecast": fc_wide,
        "Forecast Detail": fc,
        "Forecast Accuracy": backtest,
        "Model Params": params,
        "Inventory KPIs": inv,
        "Fill Rate Monthly": r["monthly_stockouts"],
        "Supplier Scorecard": r["supplier_performance"],
        "Reorder Plan": plan,
    }
    write_excel(sheets, OUT / "Retail_Analytics_Report.xlsx")
    counts = export_powerbi(con, fc, plan, r["abc_classification"])
    con.close()

    # console summary
    pd.set_option("display.width", 160)
    print("\nKPIs\n" + kpi.to_string(index=False))
    print("\nForecast accuracy (6-month hold-out)\n" + backtest.to_string(index=False))
    print("\nNext 6 months forecast (units)\n" + fc_wide.to_string(index=False))
    print("\nReorder plan status\n" + plan.status.value_counts().to_string())
    print("\nPower BI tables:", counts)
    print(f"\nWrote {OUT / 'Retail_Analytics_Report.xlsx'}")


if __name__ == "__main__":
    main()
